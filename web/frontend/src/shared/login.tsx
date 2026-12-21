import { useState, type FormEvent } from "react"
import { Fingerprint, KeyRound, Loader2, ShieldCheck } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardDescription, CardFooter, CardHeader, CardTitle } from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import { InputOTP, InputOTPGroup, InputOTPSeparator, InputOTPSlot } from "@/components/ui/input-otp"
import { Label } from "@/components/ui/label"
import { api, setCsrf } from "@/lib/api"
import { useAuth } from "@/lib/auth"
import { registerPasskey, signInWithPasskey } from "@/lib/webauthn"
import { ErrorNote } from "./bits"

function passkeyError(e: unknown) {
  const err = e as Error
  if (err.name === "NotAllowedError") return "The passkey request was cancelled or timed out."
  return err.message
}

function Frame({ title, description, children, footer }: {
  title: string; description: string; children: React.ReactNode; footer?: React.ReactNode
}) {
  return (
    <div className="bg-muted/40 flex min-h-svh items-center justify-center p-6">
      <div className="w-full max-w-sm">
        <div className="mb-6 grid justify-items-center gap-1">
          <div className="flex items-center gap-2">
            <div className="bg-primary text-primary-foreground flex size-9 items-center justify-center rounded-lg">
              <ShieldCheck className="size-5" />
            </div>
            <span className="text-xl font-semibold tracking-tight">SISAL</span>
          </div>
          <span className="text-muted-foreground text-xs">Secure Identity System Authenticated Logon</span>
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

function Divider({ text }: { text: string }) {
  return (
    <div className="after:border-border relative text-center text-xs after:absolute after:inset-0 after:top-1/2 after:z-0 after:flex after:items-center after:border-t">
      <span className="bg-card text-muted-foreground relative z-10 px-2 uppercase">{text}</span>
    </div>
  )
}

function Enroll({ onDone }: { onDone: () => void }) {
  const [name, setName] = useState("Security key")
  const [error, setError] = useState<string | null>(null)
  const [done, setDone] = useState(false)
  async function go() {
    setError(null)
    try {
      await registerPasskey(name)
      setDone(true)
    } catch (e) {
      setError(passkeyError(e))
    }
  }
  if (done)
    return (
      <Frame title="Passkey registered" description="Your setup code no longer works. From now on you sign in with this passkey.">
        <Button className="w-full" onClick={onDone}><Fingerprint /> Sign in with your passkey</Button>
      </Frame>
    )
  return (
    <Frame title="Register your passkey" description="Admin work needs a passkey. Use a security key, or a device with a PIN or fingerprint.">
      <div className="grid gap-4">
        <ErrorNote message={error} />
        <div className="grid gap-2">
          <Label htmlFor="pkname">Name for this passkey</Label>
          <Input id="pkname" value={name} maxLength={60} onChange={(e) => setName(e.target.value)} />
        </div>
        <Button onClick={() => void go()}><KeyRound /> Register passkey</Button>
      </div>
    </Frame>
  )
}

export function LoginPage({ portal }: { portal: "public" | "admin" }) {
  const { me, refresh } = useAuth()
  const [bootstrap, setBootstrap] = useState(false)
  const [reason, setReason] = useState("")
  const done = () => void refresh()

  if (me?.stage === "enroll") return <Enroll onDone={() => { setBootstrap(false); void refresh() }} />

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

  if (portal === "admin")
    return (
      <Frame title="Administration" description="Sign in with your passkey."
        footer={
          <Button variant="link" size="sm" onClick={() => setBootstrap((b) => !b)}>
            {bootstrap ? "Back to passkey sign-in" : "First time? Use your setup code"}
          </Button>
        }>
        {bootstrap ? (
          <PasswordForm onDone={done} withReason />
        ) : (
          <div className="grid gap-4">
            <PasskeyButton label="Sign in with passkey" onDone={done} variant="default" reason={reason || undefined} />
            <div className="grid gap-2">
              <Label htmlFor="ereason" className="text-muted-foreground text-xs">Reason (emergency accounts only)</Label>
              <Input id="ereason" value={reason} maxLength={200} onChange={(e) => setReason(e.target.value)} />
            </div>
          </div>
        )}
      </Frame>
    )

  return (
    <Frame title="Welcome back" description="Sign in to see your cards and access.">
      <div className="grid gap-5">
        <PasskeyButton label="Sign in with a passkey" onDone={done} />
        <Divider text="or use your password" />
        <PasswordForm onDone={done} />
      </div>
    </Frame>
  )
}
