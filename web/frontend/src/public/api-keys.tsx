/** The pages for people outside who look after API keys: registering, signing up with an invitation, and their own keys. They are not SISAL
 *  users, so these pages have a sign-in of their own, with a passkey (sisal_web/views/api_keys.py). */

import { useCallback, useEffect, useState, type FormEvent } from "react"
import { Link, useLocation, useNavigate } from "react-router"
import { Ban, Fingerprint, KeyRound, Loader2, LogOut, MailCheck, Plus, RefreshCw } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { api, ApiError, setKeyCsrf } from "@/lib/api"
import { CompanyLogo } from "@/lib/branding"
import { fmtDate, fmtTime } from "@/lib/use-api"
import { passkeyError, signInForKeys, signUpForKey } from "@/lib/webauthn"
import { type ApiKey, Ends, NewKey, Overlap, RightBoxes, RIGHTS, Rights, where, YES_NO } from "@/shared/api-keys"
import { Empty, ErrorNote, Loading, StatusBadge } from "@/shared/bits"
import { Frame } from "@/shared/login"

type Holder = { csrf: string; name: string; email: string; company: string; fresh: boolean; keys: ApiKey[]; access: Access; rights: string[]; max_own: number; address: string }
type Access = { scopes: string[]; sites: string[] | null; valid_to: string | null; wanted: string[] }
type Invitation = { kind: "key" | "passkey" | "account"; name: string; email: string; company: string; system: string; scopes: string[]; sites: string[] | null; days: number; expires_at: string; known: boolean }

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

/** Runs something that needs a passkey used in the last five minutes, and signs in again when the server asks for it. */
async function fresh<T>(ask: () => Promise<T>): Promise<T> {
  try { return await ask() } catch (e) {
    if (![401, 403].includes((e as ApiError).status)) throw e
    await signInForKeys()
    return ask()
  }
}

/** Register without an invitation. The answer is the same for an address that already has an account. */
export function RegisterPage() {
  const [f, setF] = useState({ name: "", company: "", email: "" })
  const [open, setOpen] = useState<boolean | null>(null)
  const [sent, setSent] = useState<{ demo_link: string | null } | null>(null)
  const { busy, err, run } = useAction()
  useEffect(() => { void run(async () => setOpen((await api.get<{ open: boolean }>("/api/keys/open/registration")).open)) }, [run])
  const back = <p className="mt-4 text-center text-sm"><Link to="/api-keys" className="text-primary underline-offset-2 hover:underline">I already have an account</Link></p>
  if (sent) return (
    <Frame title="Check your e-mail" description={`We have sent a mail to ${f.email}. Open the link in it within 24 hours to confirm the address.`}>
      <MailCheck className="text-primary mx-auto size-10" />
      {sent.demo_link && <div className="mt-4 rounded-md border p-3 text-sm"><p className="mb-2">This is the demo, and it has no mail server. This link would have been in the mail:</p><a href={sent.demo_link} className="text-primary break-all underline">Confirm the address</a></div>}
    </Frame>
  )
  if (open === null && !err) return <Loading />
  if (!open && !err) return <Frame title="Registration is closed" description="You need an invitation to get an API key. Ask the company whose cards you want to check.">{back}</Frame>
  const field = (k: keyof typeof f, label: string, type: string, auto: string) => <div className="grid gap-2"><Label htmlFor={k}>{label}</Label><Input id={k} type={type} autoComplete={auto} required minLength={2} maxLength={type === "email" ? 254 : 100} value={f[k]} onChange={(e) => setF({ ...f, [k]: e.target.value })} /></div>
  return (
    <Frame title="Register for an API key" description="Ask from your own system if a card is active, and get yes or no.">
      <form className="grid gap-4" onSubmit={(e: FormEvent) => { e.preventDefault(); void run(async () => setSent(await api.post("/api/keys/open/register", f))) }}>
        {field("name", "Name", "text", "name")}{field("company", "Company", "text", "organization")}{field("email", "E-mail", "email", "email")}
        <ErrorNote message={err} />
        <Button type="submit" disabled={busy}>{busy && <Loader2 className="animate-spin" />}Register</Button>
        <p className="text-muted-foreground text-xs">SISAL saves what you write here to know who looks after the key. It is deleted after 24 hours if you do not confirm the address, and otherwise 90 days after your last key has ended.</p>
      </form>
      {back}
    </Frame>
  )
}

/** The page behind the link in an invitation, or in the mail to somebody who registers. The secret is after the #, which the browser never sends by itself. */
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
  if (inv.kind === "account") return (
    <Frame title="Choose how to sign in" description={`${inv.name}, your address ${inv.email} is confirmed when you finish.`}>
      <ErrorNote message={err} />
      <Button className="w-full" disabled={busy} onClick={() => void run(async () => done((await signUpForKey(link)).key))}>{busy ? <Loader2 className="animate-spin" /> : <Fingerprint />} Register passkey</Button>
      <p className="text-muted-foreground mt-3 text-center text-xs">You use the passkey instead of a password. Then you can make your first key.</p>
    </Frame>
  )
  return (
    <Frame title="Sign up for an API key" description={`${inv.name}, you have been invited to look after this key.`}>
      <dl className="mb-4 grid gap-3 text-sm">
        <div><dt className="text-muted-foreground">System</dt><dd className="font-medium">{inv.system}, {inv.company}</dd></div>
        <div><dt className="text-muted-foreground">It may</dt><dd><ul className="grid gap-1"><li>{YES_NO.text}</li>{inv.scopes.map((s) => <li key={s}><span className="font-medium">{RIGHTS[s]?.label ?? s}.</span> {RIGHTS[s]?.text}</li>)}</ul></dd></div>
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
      <p className="text-muted-foreground mt-4 text-center text-xs">Lost your passkey? Ask the company whose cards you check for a new link.</p>
      <Button asChild variant="outline" className="mt-4 w-full"><Link to="/api-keys/register">Register</Link></Button>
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
        <div className="flex flex-wrap items-start gap-3"><div className="min-w-0 flex-1"><h1 className="text-2xl font-semibold tracking-tight">My API keys</h1><p className="text-muted-foreground mt-1 text-sm">Some systems call it an API token. Make one key for each system.</p></div>
          <NewOwnKey me={me} reload={load} /></div>
        <ErrorNote message={err} />
        {me.keys.map((k) => <KeyCard key={k.id} k={k} reload={load} />)}
        {!me.keys.length && <Empty>You have no keys yet. Make one with the button above.</Empty>}
        <AccessCard me={me} reload={load} />
        <HowTo address={me.address} />
      </main>
    </div>
  )
}

/** Make a key, and see it once. */
function NewOwnKey({ me, reload }: { me: Holder; reload: () => Promise<void> }) {
  const [open, setOpen] = useState(false)
  const [name, setName] = useState("")
  const [key, setKey] = useState<string | null>(null)
  const { busy, err, run } = useAction()
  const full = me.keys.filter((k) => k.own && k.status === "active").length >= me.max_own
  const make = () => run(async () => { setKey((await fresh(() => api.post<{ key: string }>("/api/keys/own", { name }))).key); await reload() })
  return (
    <>
      <Button disabled={full} title={full ? `You can have ${me.max_own} keys` : undefined} onClick={() => { setName(""); setKey(null); setOpen(true) }}><Plus /> New key</Button>
      <Dialog open={open} onOpenChange={(o) => !o && setOpen(false)}>
        <DialogContent>
          <DialogHeader><DialogTitle>{key ? "Copy the key now" : "New key"}</DialogTitle><DialogDescription>{key ? "It is shown only once." : "It lasts a year, and you can revoke it at any time."}</DialogDescription></DialogHeader>
          <ErrorNote message={err} />
          {key ? <NewKey value={key} /> : <form id="new-key" className="grid gap-2" onSubmit={(e) => { e.preventDefault(); void make() }}>
            <Label htmlFor="kname">System that will use it</Label><Input id="kname" value={name} maxLength={60} minLength={3} required placeholder="Gate at the south entrance" onChange={(e) => setName(e.target.value)} /></form>}
          <DialogFooter>{key ? <Button onClick={() => setOpen(false)}>I have saved it</Button>
            : <Button type="submit" form="new-key" disabled={busy || name.trim().length < 3}>{busy && <Loader2 className="animate-spin" />}Create key</Button>}</DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  )
}

/** What the keys that I make may do, and a way to ask for more. */
function AccessCard({ me, reload }: { me: Holder; reload: () => Promise<void> }) {
  const a = me.access
  const [open, setOpen] = useState(false)
  const [scopes, setScopes] = useState<string[]>([])
  const [purpose, setPurpose] = useState("")
  const { busy, err, run } = useAction()
  return (
    <Card>
      <CardHeader><CardTitle>What your keys may do</CardTitle><CardDescription>{a.scopes.length ? `${where(a.sites)}, to ${fmtDate(a.valid_to!)}. It counts for the keys that you make yourself.` : "The keys that you make can ask if a card is active. An admin decides if they may do more."}</CardDescription></CardHeader>
      <CardContent className="grid justify-items-start gap-4">
        <Rights scopes={a.scopes} />
        {!!a.wanted.length && <p className="text-warning text-sm">You have asked for: {a.wanted.map((s) => RIGHTS[s]?.label ?? s).join(", ")}. You get a mail when an admin has answered.</p>}
        <Button size="sm" variant="outline" onClick={() => { setScopes(a.wanted); setPurpose(""); setOpen(true) }}>Ask for more</Button>
      </CardContent>
      <Dialog open={open} onOpenChange={(o) => !o && setOpen(false)}>
        <DialogContent className="max-h-[92svh] overflow-y-auto">
          <DialogHeader><DialogTitle>Ask for more access</DialogTitle><DialogDescription>An admin decides what you get, at which sites and for how long.</DialogDescription></DialogHeader>
          <ErrorNote message={err} />
          <div className="grid gap-3"><RightBoxes all={me.rights} scopes={scopes} onChange={setScopes} /></div>
          <div className="grid gap-2"><Label htmlFor="purpose">What do you need it for, and at which site?</Label>
            <textarea id="purpose" rows={3} maxLength={300} value={purpose} onChange={(e) => setPurpose(e.target.value)} className="border-input focus-visible:border-ring focus-visible:ring-ring/50 rounded-md border bg-transparent px-3 py-2 text-sm outline-none focus-visible:ring-[3px]" /></div>
          <DialogFooter><Button disabled={busy || !scopes.length || purpose.trim().length < 10} onClick={() => void run(async () => { await api.post("/api/keys/ask", { scopes, purpose }); await reload(); setOpen(false) })}>Send</Button></DialogFooter>
        </DialogContent>
      </Dialog>
    </Card>
  )
}

/** The simplest call, to copy. */
function HowTo({ address }: { address: string }) {
  return (
    <Card>
      <CardHeader><CardTitle>Is this card active?</CardTitle><CardDescription>Read the QR code on the card. It is a link: send the last 24 characters of it. The answer is only yes or no.</CardDescription></CardHeader>
      <CardContent className="grid gap-3">
        <pre className="bg-muted overflow-x-auto rounded-md p-3 text-xs">{`curl ${address} \\
  -H "Authorization: Bearer $KEY" -H "Content-Type: application/json" \\
  -d '{"qr": "F48EE0624508DE0D314542D0"}'

{"active": true}`}</pre>
        <p className="text-muted-foreground text-sm">Yes does not show who holds the card, and the code can be copied. Compare the picture on the card with the person.</p>
      </CardContent>
    </Card>
  )
}

/** One key, with its buttons. */
function KeyCard({ k, reload }: { k: ApiKey; reload: () => Promise<void> }) {
  const [open, setOpen] = useState<"reissue" | "revoke" | null>(null)
  const [overlap, setOverlap] = useState(24)
  const [key, setKey] = useState<string | null>(null)
  const { busy, err, run } = useAction()
  async function reissue() {
    setKey((await fresh(() => api.post<{ key: string }>(`/api/keys/${k.id}/reissue`, { overlap }))).key)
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
          <DialogHeader><DialogTitle>Revoke {k.name}?</DialogTitle><DialogDescription>The key stops at once and cannot be turned on again.{!k.own && " To get another one with the same access you need a new invitation."}</DialogDescription></DialogHeader>
          <ErrorNote message={err} />
          <DialogFooter><Button variant="outline" onClick={() => setOpen(null)}>Keep it</Button>
            <Button variant="destructive" disabled={busy} onClick={() => void run(async () => { await api.post(`/api/keys/${k.id}/revoke`); await reload(); setOpen(null) })}>Revoke the key</Button></DialogFooter>
        </DialogContent>
      </Dialog>
    </Card>
  )
}
