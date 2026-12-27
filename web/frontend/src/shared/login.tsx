/** Sign-in for both sites: password, second factor, passkey, and registering a method with an enrolment code.
 *  The server decides the stage (me.stage); this file only shows the page for it. */

import { useState, type FormEvent } from "react"
import { Fingerprint, KeyRound, Loader2, LogOut, QrCode, ShieldCheck, Smartphone, UserPlus } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardDescription, CardFooter, CardHeader, CardTitle } from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import { InputOTP, InputOTPGroup, InputOTPSeparator, InputOTPSlot } from "@/components/ui/input-otp"
import { Label } from "@/components/ui/label"
import { api, setCsrf } from "@/lib/api"
import { useAuth, type Other } from "@/lib/auth"
import { CompanyLogo } from "@/lib/branding"
import { registerPasskey, resumeWithPasskey, signInWithPasskey } from "@/lib/webauthn"
import { Avatar, AvatarFallback } from "@/components/ui/avatar"
import { initials } from "./app-shell"
import { ErrorNote } from "./bits"

/** A cancelled or timed-out passkey prompt gets a plain message; other errors keep their own. */
export function passkeyError(e: unknown) {
  const err = e as Error
  if (err.name === "NotAllowedError") return "The passkey request was cancelled or timed out."
  return err.message
}

/** The centred card that every sign-in step is shown in, also for holders of API keys. */
export function Frame({ title, description, children, footer }: {
  title: string; description: string; children: React.ReactNode; footer?: React.ReactNode
}) {
  return (
    <div className="bg-muted/40 flex min-h-svh items-center justify-center p-6">
      <div className="w-full max-w-sm">
        <div className="mb-6 grid justify-items-center gap-1">
          <CompanyLogo className="mb-4" />
          <div className="flex items-center gap-2">
            <div className="bg-primary text-primary-foreground flex size-9 items-center justify-center rounded-lg">
              <ShieldCheck className="size-5" />
            </div>
            <span className="text-xl font-semibold tracking-tight">SISAL</span>
          </div>
          <span className="text-muted-foreground text-xs">Secure Identity System Authentication and Logon</span>
        </div>
        <Card>
          <CardHeader className="text-center">
            <CardTitle className="text-xl">{title}</CardTitle>
            <CardDescription>{description}</CardDescription>
          </CardHeader>
          <CardContent>{children}</CardContent>
          {footer && <CardFooter className="justify-center">{footer}</CardFooter>}
        </Card>
        <p className="text-muted-foreground mt-6 text-center text-xs">
          Protected by multi-factor authentication. Every sign-in is logged.
        </p>
      </div>
    </div>
  )
}

/** Second step with a six-digit code from an authenticator app. send is given when somebody continues their locked session. */
function OtpStep({ onDone, send = (code) => api.post("/api/auth/totp", { code }) }: {
  onDone: () => void; send?: (code: string) => Promise<unknown>
}) {
  const [code, setCode] = useState("")
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  async function submit(value: string) {
    setBusy(true)
    setError(null)
    try {
      await send(value)
      onDone()
    } catch (e) {
      setError((e as Error).message)
      setCode("")
    } finally {
      setBusy(false)
    }
  }
  return (
    <div className="grid gap-3">
      <Label className="justify-center">Code from your authenticator app</Label>
      <div className="flex justify-center">
        <InputOTP maxLength={6} value={code} disabled={busy} autoFocus inputMode="numeric"
          onChange={setCode} onComplete={(v: string) => void submit(v)}>
          <InputOTPGroup><InputOTPSlot index={0} /><InputOTPSlot index={1} /><InputOTPSlot index={2} /></InputOTPGroup>
          <InputOTPSeparator />
          <InputOTPGroup><InputOTPSlot index={3} /><InputOTPSlot index={4} /><InputOTPSlot index={5} /></InputOTPGroup>
        </InputOTP>
      </div>
      <ErrorNote message={error} />
    </div>
  )
}

/** First step with a username and password. withReason adds the field that emergency accounts must fill in. */
function PasswordForm({ onDone, withReason }: { onDone: () => void; withReason?: boolean }) {
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    const f = new FormData(e.currentTarget)
    setBusy(true)
    setError(null)
    try {
      const r = await api.post<{ csrf: string }>("/api/auth/login", {
        username: f.get("username"), password: f.get("password"), reason: f.get("reason") || undefined,
      })
      setCsrf(r.csrf)
      onDone()
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setBusy(false)
    }
  }
  return (
    <form onSubmit={submit} className="grid gap-4" autoComplete="on">
      <ErrorNote message={error} />
      <div className="grid gap-2">
        <Label htmlFor="username">Username</Label>
        <Input id="username" name="username" autoComplete="username webauthn" required maxLength={100} />
      </div>
      <div className="grid gap-2">
        <Label htmlFor="password">Password</Label>
        <Input id="password" name="password" type="password" autoComplete="current-password" required maxLength={200} />
      </div>
      {withReason && (
        <div className="grid gap-2">
          <Label htmlFor="reason">Reason (emergency accounts only)</Label>
          <Input id="reason" name="reason" maxLength={200} />
        </div>
      )}
      <Button type="submit" disabled={busy}>{busy && <Loader2 className="animate-spin" />}Continue</Button>
    </form>
  )
}

/** Sign in with a passkey, either after the password or on its own: one on this computer or a security key, or one on a phone, with
 *  a QR code on the screen. prove is given when somebody continues their locked session. phone={false} leaves out the QR code, which
 *  needs the internet. */
function PasskeyButtons({ label, onDone, variant = "outline", prove, phone = true }: {
  label: string; onDone: () => void; variant?: "outline" | "default"; phone?: boolean; prove: (byQr: boolean) => Promise<unknown>
}) {
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState<"here" | "phone" | null>(null)
  async function go(how: "here" | "phone") {
    setBusy(how)
    setError(null)
    try {
      await prove(how === "phone")
      onDone()
    } catch (e) {
      setError(passkeyError(e))
    } finally {
      setBusy(null)
    }
  }
  return (
    <div className="grid gap-3">
      <ErrorNote message={error} />
      <Button variant={variant} onClick={() => void go("here")} disabled={!!busy}>
        {busy === "here" ? <Loader2 className="animate-spin" /> : <Fingerprint />} {label}
      </Button>
      {phone && <Button variant="outline" onClick={() => void go("phone")} disabled={!!busy}>
        {busy === "phone" ? <Loader2 className="animate-spin" /> : <QrCode />} Scan a QR code with your phone
      </Button>}
    </div>
  )
}

/** A line with a word in the middle, between two ways to sign in. */
function Divider({ text }: { text: string }) {
  return (
    <div className="after:border-border relative text-center text-xs after:absolute after:inset-0 after:top-1/2 after:z-0 after:flex after:items-center after:border-t">
      <span className="bg-card text-muted-foreground relative z-10 px-2 uppercase">{text}</span>
    </div>
  )
}

/** Redeem the one-time code from the service desk (given after an ID check). */
function EnrolForm({ onDone }: { onDone: () => void }) {
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    const f = new FormData(e.currentTarget)
    setBusy(true)
    setError(null)
    try {
      const r = await api.post<{ csrf: string }>("/api/auth/enrol", { username: f.get("username"), code: f.get("code") })
      setCsrf(r.csrf)
      onDone()
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setBusy(false)
    }
  }
  return (
    <form onSubmit={submit} className="grid gap-4" autoComplete="off">
      <ErrorNote message={error} />
      <div className="grid gap-2">
        <Label htmlFor="eusername">Username</Label>
        <Input id="eusername" name="username" autoComplete="username" required maxLength={100} />
      </div>
      <div className="grid gap-2">
        <Label htmlFor="ecode">Enrolment code</Label>
        <Input id="ecode" name="code" required minLength={20} maxLength={40} placeholder="XXXXX-XXXXX-XXXXX-XXXXX"
          className="font-mono uppercase" spellCheck={false} autoCapitalize="characters" />
        <p className="text-muted-foreground text-xs">You get it at the service desk after showing your ID. It works once, for 30 minutes.</p>
      </div>
      <Button type="submit" disabled={busy}>{busy && <Loader2 className="animate-spin" />}Continue</Button>
    </form>
  )
}

/** Enrolment session: register exactly one second factor, then sign in again with it. */
function Enroll({ onDone }: { onDone: () => void }) {
  const { me } = useAuth()
  const [name, setName] = useState("Security key")
  const [error, setError] = useState<string | null>(null)
  const [done, setDone] = useState<string | null>(null)
  const [totp, setTotp] = useState<{ secret: string; qr: string } | null>(null)
  const [code, setCode] = useState("")
  const admin = me?.portal !== "public"
  const recovery = me?.enrol?.purpose === "recovery"
  async function go(fn: () => Promise<unknown>, what: string) {
    setError(null)
    try { await fn(); setDone(what) } catch (e) { setError(passkeyError(e)); setCode("") }
  }
  if (done)
    return (
      <Frame title={`${done} registered`} description={`Your enrolment code no longer works.${recovery ? " Your old sign-in methods were removed, and every old session ended." : ""} Sign in with it now.`}>
        <Button className="w-full" onClick={onDone}><Fingerprint /> Sign in</Button>
      </Frame>
    )
  if (totp)
    return (
      <Frame title="Set up your authenticator app" description="Scan the code, then type the six digits the app shows.">
        <div className="grid justify-items-center gap-4">
          <ErrorNote message={error} />
          <img src={totp.qr} alt="QR code for the authenticator app" className="size-48 rounded-md border bg-white p-1" />
          <code className="bg-muted rounded px-2 py-1 text-xs break-all">{totp.secret}</code>
          <InputOTP maxLength={6} value={code} onChange={setCode} inputMode="numeric"
            onComplete={(v: string) => void go(() => api.post("/api/auth/totp/confirm", { code: v }), "Authenticator app")}>
            <InputOTPGroup>{[0, 1, 2, 3, 4, 5].map((i) => <InputOTPSlot key={i} index={i} />)}</InputOTPGroup>
          </InputOTP>
        </div>
      </Frame>
    )
  return (
    <Frame title={recovery ? "Replace your sign-in method" : "Register your sign-in method"}
      description={admin ? "Admin work needs a passkey. Use a security key, or a device with a PIN or fingerprint."
        : "A passkey is the safest choice. You can also use an authenticator app."}>
      <div className="grid gap-4">
        <ErrorNote message={error} />
        {recovery && <p className="text-muted-foreground text-sm">Your ID was checked. When you finish, every older passkey and app is removed.</p>}
        <div className="grid gap-2">
          <Label htmlFor="pkname">Name for this passkey</Label>
          <Input id="pkname" value={name} maxLength={60} onChange={(e) => setName(e.target.value)} />
        </div>
        <Button onClick={() => void go(() => registerPasskey(name), "Passkey")}><KeyRound /> Register passkey</Button>
        <Button variant="outline" onClick={() => void go(() => registerPasskey(name, true), "Passkey")}><QrCode /> Register on your phone with a QR code</Button>
        {me?.enrol?.totp_allowed && (
          <>
            <Divider text="or" />
            <Button variant="outline" onClick={() => void api.post<{ secret: string; qr: string }>("/api/auth/totp/setup").then(setTotp, (e) => setError((e as Error).message))}>
              <Smartphone /> Use an authenticator app
            </Button>
          </>
        )}
      </div>
    </Frame>
  )
}

/** One security key of the emergency account. onFail is for after an error, when the server may have started the sign-in again. */
function SecurityKeyButton({ label, reason, disabled, onDone, onFail }: {
  label: string; reason?: string; disabled?: boolean; onDone: () => void; onFail?: () => void
}) {
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  async function go() {
    setBusy(true); setError(null)
    try { await signInWithPasskey(reason); onDone() } catch (e) { setError(passkeyError(e)); onFail?.() } finally { setBusy(false) }
  }
  return (
    <div className="grid gap-3">
      <ErrorNote message={error} />
      <Button onClick={() => void go()} disabled={disabled || busy}>{busy ? <Loader2 className="animate-spin" /> : <KeyRound />} {label}</Button>
    </div>
  )
}

/** Those who are signed in in this browser. All are locked: whoever is chosen proves their own second factor. */
function ChooseUser({ others, onChoose, onNew }: { others: Other[]; onChoose: (o: Other) => void; onNew: () => void }) {
  const { refresh, tellTabs } = useAuth()
  const everybodyOut = () => void api.post("/api/auth/logout-all").catch(() => undefined).then(() => { tellTabs(); return refresh() })
  return (
    <Frame title="Switch user" description="Signed in on this computer, and locked. Choose your name and confirm it's you."
      footer={<Button variant="link" size="sm" onClick={everybodyOut}><LogOut /> Sign out everyone</Button>}>
      <div className="grid gap-2">
        {others.map((o) => (
          <Button key={o.ref} variant="outline" className="h-auto justify-start gap-3 py-2.5" onClick={() => onChoose(o)}>
            <Avatar className="size-8 rounded-lg"><AvatarFallback className="rounded-lg">{initials(o.name)}</AvatarFallback></Avatar>
            <span className="grid min-w-0 text-left leading-tight">
              <span className="truncate">{o.name}</span>
              <span className="text-muted-foreground truncate text-xs font-normal">{o.username}</span>
            </span>
          </Button>
        ))}
        <Button variant="ghost" className="mt-1" onClick={onNew}><UserPlus /> Sign in as somebody else</Button>
      </div>
    </Frame>
  )
}

/** Picks the step from me.stage: the list of signed-in users, enrolment, second factor, enrolment code form, or the first step of
 *  the site. */
export function LoginPage({ portal }: { portal: "public" | "admin" | "site" }) {
  const { me, refresh, tellTabs } = useAuth()
  const [withCode, setWithCode] = useState(false)
  const [reason, setReason] = useState("")
  const [emergency, setEmergency] = useState(false)
  const [chosen, setChosen] = useState<string | null>(null)         // the ref of the person who continues
  const [someoneNew, setSomeoneNew] = useState(false)
  const done = () => void refresh().then((m) => { if (m.stage === "full") tellTabs() })
  const others = me?.others ?? []
  const other = others.find((o) => o.ref === chosen)
  const back = (
    <Button variant="link" size="sm" onClick={() => { setChosen(null); setSomeoneNew(false); void refresh() }}>Back to the list</Button>
  )
  const codeLink = (
    <div className="grid justify-items-center">
      <Button variant="link" size="sm" className="h-auto whitespace-normal text-center" onClick={() => setWithCode((b) => !b)}>
        {withCode ? "Back to sign-in" : "New here, or lost your sign-in method? Use your enrolment code"}
      </Button>
      {portal === "admin" && !withCode && <Button variant="link" size="sm" onClick={() => setEmergency(true)}>Nobody can sign in? Use the emergency account</Button>}
      {others.length > 0 && !withCode && back}
    </div>
  )

  if (me?.stage === "enroll") return <Enroll onDone={() => { setWithCode(false); void refresh() }} />

  if (me?.stage === "mfa" && me.second_key)
    return (
      <Frame title="Now the other key" description="The first key is accepted. Use the other key of the same pair, with its own PIN, within 10 minutes."
        footer={<Button variant="link" size="sm" onClick={() => void api.post("/api/auth/logout").catch(() => undefined).then(refresh)}>Start again</Button>}>
        <SecurityKeyButton label="Use the second key" onDone={done} onFail={() => void refresh()} />
      </Frame>
    )

  if (me?.stage === "mfa")
    return (
      <Frame title="Confirm it's you" description="Use your second factor to finish signing in."
        footer={<Button variant="link" size="sm" onClick={() => void api.post("/api/auth/logout").catch(() => undefined).then(refresh)}>Start again</Button>}>
        <div className="grid gap-5">
          {me.methods?.passkey && <PasskeyButtons label="Use your passkey" onDone={done} variant="default" prove={(byQr) => signInWithPasskey(undefined, byQr)} />}
          {me.methods?.passkey && me.methods?.totp && <Divider text="or" />}
          {me.methods?.totp && <OtpStep onDone={done} />}
        </div>
      </Frame>
    )

  if (other)
    return (
      <Frame title="Confirm it's you" description={`Continue as ${other.name}, with your own second factor.`} footer={back}>
        <div className="grid gap-5">
          {other.methods.passkey && <PasskeyButtons label="Use your passkey" onDone={done} variant="default" prove={(byQr) => resumeWithPasskey(other.ref, byQr)} />}
          {other.methods.passkey && other.methods.totp && <Divider text="or" />}
          {other.methods.totp && <OtpStep onDone={done} send={(code) => api.post("/api/auth/resume/totp", { ref: other.ref, code })} />}
        </div>
      </Frame>
    )

  if (others.length > 0 && !someoneNew)
    return <ChooseUser others={others} onChoose={(o) => setChosen(o.ref)} onNew={() => setSomeoneNew(true)} />

  if (withCode)
    return (
      <Frame title="Use your enrolment code" description="Register a passkey or app with the one-time code from the service desk." footer={codeLink}>
        <EnrolForm onDone={done} />
      </Frame>
    )

  if (portal === "admin" && emergency)
    return (
      <Frame title="Emergency account" description="For when no admin can sign in. Both security keys of a pair are needed, one after the other."
        footer={<Button variant="link" size="sm" onClick={() => setEmergency(false)}>Back to sign-in</Button>}>
        <div className="grid gap-4">
          <div className="grid gap-2">
            <Label htmlFor="ereason">Your user name, and what has happened</Label>
            <Input id="ereason" value={reason} maxLength={200} autoComplete="off" onChange={(e) => setReason(e.target.value)} />
            <p className="text-muted-foreground text-xs">At least 10 characters. It is logged, and another admin reviews every use.</p>
          </div>
          <SecurityKeyButton label="Use the first key" onDone={done} reason={reason.trim()} disabled={reason.trim().length < 10} />
        </div>
      </Frame>
    )

  if (portal === "site")
    return (
      <Frame title="Site administration" description="Sign in with the passkey you registered at this site." footer={codeLink}>
        <PasskeyButtons label="Sign in with passkey" onDone={done} variant="default" phone={false} prove={(byQr) => signInWithPasskey(undefined, byQr)} />
      </Frame>
    )

  if (portal === "admin")
    return (
      <Frame title="Administration" description="Sign in with your passkey." footer={codeLink}>
        <PasskeyButtons label="Sign in with passkey" onDone={done} variant="default" prove={(byQr) => signInWithPasskey(undefined, byQr)} />
      </Frame>
    )

  return (
    <Frame title="Welcome back" description="Sign in to see your cards and access." footer={codeLink}>
      <div className="grid gap-5">
        <PasskeyButtons label="Sign in with a passkey" onDone={done} prove={(byQr) => signInWithPasskey(undefined, byQr)} />
        <Divider text="or use your password" />
        <PasswordForm onDone={done} />
      </div>
    </Frame>
  )
}
