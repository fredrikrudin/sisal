/** The pages for people outside who look after API keys: signing up with an invitation, and their own keys. They are not SISAL
 *  users, so these pages have a sign-in of their own, with a passkey (sisal_web/views/api_keys.py). */

import { useCallback, useEffect, useState } from "react"
import { Link, useLocation, useNavigate } from "react-router"
import { Ban, Fingerprint, KeyRound, Loader2, LogOut, RefreshCw } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { api, ApiError, setKeyCsrf } from "@/lib/api"
import { CompanyLogo } from "@/lib/branding"
import { fmtDate, fmtTime } from "@/lib/use-api"
import { passkeyError, signInForKeys, signUpForKey } from "@/lib/webauthn"
import { type ApiKey, Ends, NewKey, Overlap, RIGHTS, Rights, where } from "@/shared/api-keys"
import { Empty, ErrorNote, Loading, StatusBadge } from "@/shared/bits"
import { Frame } from "@/shared/login"

type Holder = { csrf: string; name: string; email: string; company: string; fresh: boolean; keys: ApiKey[] }
type Invitation = { kind: "key" | "passkey"; name: string; email: string; company: string; system: string; scopes: string[]; sites: string[] | null; days: number; expires_at: string; known: boolean }

/** Runs one thing at a time, and keeps its error for the page. */
function useAction() {
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const run = useCallback(async (fn: () => Promise<unknown>) => {
    setBusy(true); setErr(null)
    try { await fn() } catch (e) { setErr(passkeyError(e)) } finally { setBusy(false) }
  }, [])
  return { busy, err, run }
}

/** The page behind the link in an invitation. The secret is after the #, which the browser never sends by itself. */
export function SignUpPage() {
  const link = useLocation().hash.slice(1)
  const navigate = useNavigate()
  const [inv, setInv] = useState<Invitation | null>(null)
  const [bad, setBad] = useState<string | null>(null)
  const [key, setKey] = useState<string | null>(null)
  const { busy, err, run } = useAction()
  useEffect(() => { api.post<Invitation>("/api/keys/open/invitation", { link }).then(setInv, (e) => setBad((e as Error).message)) }, [link])

  if (key) return <Frame title="Your API key" description="Copy it now. It is shown only once."><div className="grid gap-4"><NewKey value={key} /><Button onClick={() => void navigate("/api-keys", { replace: true })}>I have saved it</Button></div></Frame>
  if (bad) return <Frame title="This link does not work" description={bad}><Button asChild variant="outline" className="w-full"><Link to="/api-keys">Go to my API keys</Link></Button></Frame>
  if (!inv) return <Loading />

  const done = (k: string | null) => k ? setKey(k) : void navigate("/api-keys", { replace: true })
  if (inv.kind === "passkey") return (
    <Frame title="Register a new passkey" description={`${inv.name}, your older passkeys stop working when you finish. Your API keys are not changed.`}>
      <ErrorNote message={err} />
      <Button className="w-full" disabled={busy} onClick={() => void run(async () => done((await signUpForKey(link)).key))}>{busy ? <Loader2 className="animate-spin" /> : <Fingerprint />} Register passkey</Button>
    </Frame>
  )
  return (
    <Frame title="Sign up for an API key" description={`${inv.name}, you have been invited to look after this key.`}>
      <dl className="mb-4 grid gap-3 text-sm">
        <div><dt className="text-muted-foreground">System</dt><dd className="font-medium">{inv.system}, {inv.company}</dd></div>
        <div><dt className="text-muted-foreground">It may</dt><dd><ul className="grid gap-1">{inv.scopes.map((s) => <li key={s}><span className="font-medium">{RIGHTS[s]?.label ?? s}.</span> {RIGHTS[s]?.text}</li>)}</ul></dd></div>
        <div><dt className="text-muted-foreground">It works at</dt><dd className="font-medium">{where(inv.sites)}</dd></div>
        <div><dt className="text-muted-foreground">It lasts</dt><dd className="font-medium">{inv.days} days from today</dd></div>
      </dl>
      <p className="text-muted-foreground mb-4 text-xs">SISAL saves your name, {inv.email} and your passkey to know who looks after the key. Sign-ins and changes are logged. Your details are deleted 90 days after your last key has ended.</p>
      <ErrorNote message={err} />
      <Button className="w-full" disabled={busy} onClick={() => void run(async () => {
        if (!inv.known) return done((await signUpForKey(link)).key)
        await signInForKeys()
        done((await api.post<{ key: string }>("/api/keys/accept", { link })).key)
      })}>{busy ? <Loader2 className="animate-spin" /> : <Fingerprint />} {inv.known ? "Sign in and get the key" : "Register passkey and get the key"}</Button>
      <p className="text-muted-foreground mt-3 text-center text-xs">{inv.known ? "You already have a passkey here." : "You use the passkey to come back and look after the key. "}The link works until {fmtTime(inv.expires_at)}.</p>
    </Frame>
  )
}

/** My API keys: see what they may do, get a new one, or stop one. */
export function ApiKeysPage() {
  const [me, setMe] = useState<Holder | null | "out">(null)
  const { busy, err, run } = useAction()
  const load = useCallback(async () => {
    try {
      const m = await api.get<Holder>("/api/keys/me")
      setKeyCsrf(m.csrf)
      setMe(m)
    } catch (e) {
      if ((e as ApiError).status !== 401) throw e
      setMe("out")
    }
  }, [])
  useEffect(() => { void run(load) }, [load, run])
  if (me === "out") return (
    <Frame title="My API keys" description="For people who look after an API key for a system.">
      <ErrorNote message={err} />
      <Button className="w-full" disabled={busy} onClick={() => void run(async () => { await signInForKeys(); await load() })}>{busy ? <Loader2 className="animate-spin" /> : <Fingerprint />} Sign in with passkey</Button>
      <p className="text-muted-foreground mt-4 text-center text-xs">You need an invitation to get a key. Lost your passkey? Ask whoever invited you for a new link.</p>
    </Frame>
  )
  if (!me) return err ? <main className="p-6"><ErrorNote message={err} /></main> : <Loading />
  return (
    <div className="bg-muted/40 min-h-svh">
      <header className="bg-background flex h-14 items-center gap-3 border-b px-5">
        <CompanyLogo /><KeyRound className="text-primary size-5" /><span className="font-semibold">API keys</span>
        <span className="text-muted-foreground ml-auto text-sm max-sm:hidden">{me.name}, {me.company}</span>
        <Button variant="ghost" size="sm" className="max-sm:ml-auto" onClick={() => void run(async () => { await api.post("/api/keys/sign-out"); setMe("out") })}><LogOut /> Sign out</Button>
      </header>
      <main className="mx-auto grid max-w-3xl gap-6 px-5 py-8">
        <div><h1 className="text-2xl font-semibold tracking-tight">My API keys</h1><p className="text-muted-foreground mt-1 text-sm">What each key may do, and where, is decided by the admins. Ask them if you need a change or a later end date.</p></div>
        <ErrorNote message={err} />
        {me.keys.map((k) => <KeyCard key={k.id} k={k} reload={load} />)}
        {!me.keys.length && <Empty>You have no keys.</Empty>}
      </main>
    </div>
  )
}

/** One key, with its buttons. */
function KeyCard({ k, reload }: { k: ApiKey; reload: () => Promise<void> }) {
  const [open, setOpen] = useState<"reissue" | "revoke" | null>(null)
  const [overlap, setOverlap] = useState(24)
  const [key, setKey] = useState<string | null>(null)
  const { busy, err, run } = useAction()
  /** A new key needs a passkey used in the last five minutes, so sign in again when the server asks for it. */
  async function reissue() {
    const ask = () => api.post<{ key: string }>(`/api/keys/${k.id}/reissue`, { overlap })
    const r = await ask().catch(async (e) => {
      if (![401, 403].includes((e as ApiError).status)) throw e
      await signInForKeys()
      return ask()
    })
    setKey(r.key)
    await reload()
  }
  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-3">{k.name} <StatusBadge status={k.status} /></CardTitle>
        <CardDescription>{where(k.sites)}</CardDescription>
      </CardHeader>
      <CardContent className="grid gap-4">
        <Rights scopes={k.scopes} />
        <dl className="grid gap-3 text-sm sm:grid-cols-3">
          <div><dt className="text-muted-foreground">Last day</dt><dd><Ends k={k} /></dd></div>
          <div><dt className="text-muted-foreground">Last used</dt><dd>{k.last_used ? fmtTime(k.last_used) : "Never"}</dd></div>
          <div><dt className="text-muted-foreground">{k.reissued_at ? "Reissued" : "Created"}</dt><dd>{fmtDate(k.reissued_at ?? k.created_at)}</dd></div>
        </dl>
        <ErrorNote message={open ? null : err} />
        {k.status !== "revoked" && <div className="flex flex-wrap gap-2">
          {k.status === "active" && <Button size="sm" onClick={() => { setKey(null); setOverlap(24); setOpen("reissue") }}><RefreshCw /> Get a new key</Button>}
          {k.old_until && <Button size="sm" variant="outline" disabled={busy} onClick={() => void run(async () => { await api.post(`/api/keys/${k.id}/stop-old`); await reload() })}>Stop the old key now</Button>}
          <Button size="sm" variant="ghost" onClick={() => setOpen("revoke")}><Ban /> Revoke</Button>
        </div>}
      </CardContent>
      <Dialog open={open === "reissue"} onOpenChange={(o) => !o && setOpen(null)}>
        <DialogContent>
          <DialogHeader><DialogTitle>{key ? "Copy the key now" : `New key for ${k.name}`}</DialogTitle>
            <DialogDescription>{key ? "It is shown only once." : "The new key has the same access rights, sites and last day."}</DialogDescription></DialogHeader>
          <ErrorNote message={err} />
          {key ? <NewKey value={key} /> : <Overlap value={overlap} onChange={setOverlap} />}
          <DialogFooter>{key ? <Button onClick={() => setOpen(null)}>I have saved it</Button>
            : <Button disabled={busy} onClick={() => void run(reissue)}>{busy && <Loader2 className="animate-spin" />}Get the new key</Button>}</DialogFooter>
        </DialogContent>
      </Dialog>
      <Dialog open={open === "revoke"} onOpenChange={(o) => !o && setOpen(null)}>
        <DialogContent>
          <DialogHeader><DialogTitle>Revoke {k.name}?</DialogTitle><DialogDescription>The key stops at once and cannot be turned on again. To get another one you need a new invitation.</DialogDescription></DialogHeader>
          <ErrorNote message={err} />
          <DialogFooter><Button variant="outline" onClick={() => setOpen(null)}>Keep it</Button>
            <Button variant="destructive" disabled={busy} onClick={() => void run(async () => { await api.post(`/api/keys/${k.id}/revoke`); await reload(); setOpen(null) })}>Revoke the key</Button></DialogFooter>
        </DialogContent>
      </Dialog>
    </Card>
  )
}
