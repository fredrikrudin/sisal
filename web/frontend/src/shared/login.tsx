/** Sign-in for both sites: password, second factor, passkey, and registering a method with an enrolment code.
 *  The server decides the stage (me.stage); this file only shows the page for it. */

import { useState, type FormEvent } from "react"
import { Fingerprint, KeyRound, Loader2, ShieldCheck, Smartphone } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardDescription, CardFooter, CardHeader, CardTitle } from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import { InputOTP, InputOTPGroup, InputOTPSeparator, InputOTPSlot } from "@/components/ui/input-otp"
import { Label } from "@/components/ui/label"
import { api, setCsrf } from "@/lib/api"
import { useAuth } from "@/lib/auth"
import { CompanyLogo } from "@/lib/branding"
import { registerPasskey, signInWithPasskey } from "@/lib/webauthn"
import { ErrorNote } from "./bits"

/** A cancelled or timed-out passkey prompt gets a plain message; other errors keep their own. */
function passkeyError(e: unknown) {
  const err = e as Error
  if (err.name === "NotAllowedError") return "The passkey request was cancelled or timed out."
  return err.message
}

/** The centred card that every sign-in step is shown in. */
function Frame({ title, description, children, footer }: {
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

/** Second step with a six-digit code from an authenticator app. */
function OtpStep({ onDone }: { onDone: () => void }) {
  const [code, setCode] = useState("")
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  async function submit(value: string) {
    setBusy(true)
    setError(null)
    try {
      await api.post("/api/auth/totp", { code: value })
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

/** Sign in with a passkey, either after the password or on its own. */
function PasskeyButton({ label, onDone, reason, variant = "outline" }: {
  label: string; onDone: () => void; reason?: string; variant?: "outline" | "default"
}) {
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  async function go() {
    setBusy(true)
    setError(null)
    try {
      await signInWithPasskey(reason)
      onDone()
    } catch (e) {
      setError(passkeyError(e))
    } finally {
      setBusy(false)
    }
  }
  return (
    <div className="grid gap-3">
      <ErrorNote message={error} />
      <Button variant={variant} onClick={() => void go()} disabled={busy}>
        {busy ? <Loader2 className="animate-spin" /> : <Fingerprint />} {label}
      </Button>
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
  const admin = me?.portal === "admin"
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

/** Picks the step from me.stage: enrolment, second factor, enrolment code form, or the first step of the site. */
export function LoginPage({ portal }: { portal: "public" | "admin" }) {
  const { me, refresh } = useAuth()
  const [withCode, setWithCode] = useState(false)
  const [reason, setReason] = useState("")
  const done = () => void refresh()
  const codeLink = (
    <Button variant="link" size="sm" onClick={() => setWithCode((b) => !b)}>
      {withCode ? "Back to sign-in" : "New here, or lost your sign-in method? Use your enrolment code"}
    </Button>
  )

  if (me?.stage === "enroll") return <Enroll onDone={() => { setWithCode(false); void refresh() }} />

  if (me?.stage === "mfa")
    return (
      <Frame title="Confirm it's you" description="Use your second factor to finish signing in.">
        <div className="grid gap-5">
          {me.methods?.passkey && <PasskeyButton label="Use your passkey" onDone={done} variant="default" />}
          {me.methods?.passkey && me.methods?.totp && <Divider text="or" />}
          {me.methods?.totp && <OtpStep onDone={done} />}
        </div>
      </Frame>
    )

  if (withCode)
    return (
      <Frame title="Use your enrolment code" description="Register a passkey or app with the one-time code from the service desk." footer={codeLink}>
        <EnrolForm onDone={done} />
      </Frame>
    )

  if (portal === "admin")
    return (
      <Frame title="Administration" description="Sign in with your passkey." footer={codeLink}>
        <div className="grid gap-4">
          <PasskeyButton label="Sign in with passkey" onDone={done} variant="default" reason={reason || undefined} />
          <div className="grid gap-2">
            <Label htmlFor="ereason" className="text-muted-foreground text-xs">Reason (emergency accounts only)</Label>
            <Input id="ereason" value={reason} maxLength={200} onChange={(e) => setReason(e.target.value)} />
          </div>
        </div>
      </Frame>
    )

  return (
    <Frame title="Welcome back" description="Sign in to see your cards and access." footer={codeLink}>
      <div className="grid gap-5">
        <PasskeyButton label="Sign in with a passkey" onDone={done} />
        <Divider text="or use your password" />
        <PasswordForm onDone={done} />
      </div>
    </Frame>
  )
}
