/** My account, the same page on both sites: password, passkeys, authenticator app and recent changes. */

import { useState } from "react"
import { Fingerprint, KeyRound, Plus, QrCode, Smartphone, Trash2 } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { InputOTP, InputOTPGroup, InputOTPSlot } from "@/components/ui/input-otp"
import { Label } from "@/components/ui/label"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { api } from "@/lib/api"
import { useAuth } from "@/lib/auth"
import { fmtDate, fmtTime } from "@/lib/use-api"
import { confirmWithPasskey, registerPasskey } from "@/lib/webauthn"
import { Empty, ErrorNote, PageHeader, Section, StatusBadge } from "./bits"

/** Every change goes through guarded(), which asks for a fresh proof first. The server enforces the same rule. */
export function SecurityPage() {
  const { me, refresh } = useAuth()
  const [error, setError] = useState<string | null>(null)
  const [adding, setAdding] = useState(false)
  const [name, setName] = useState("")
  const [totp, setTotp] = useState<{ secret: string; qr: string } | null>(null)
  const [code, setCode] = useState("")
  const [confirm, setConfirm] = useState<(() => Promise<unknown>) | null>(null)
  const [stepCode, setStepCode] = useState("")
  const [pw, setPw] = useState<{ current: string; new: string; again: string } | null>(null)
  const [done, setDone] = useState(false)
  const isAdmin = me?.account?.kind === "admin"

  async function run(fn: () => Promise<unknown>) {
    setError(null)
    try {
      await fn()
      await refresh()
    } catch (e) {
      setError((e as Error).message)
    }
  }
  /** Changes to sign-in methods need a fresh proof with an existing factor (step-up). */
  async function guarded(fn: () => Promise<unknown>) {
    const m = await refresh()
    if (m.mfa?.fresh) return run(fn)
    setStepCode("")
    setConfirm(() => fn)
  }
  async function confirmed(proof: () => Promise<unknown>) {
    const next = confirm
    setError(null)
    try {
      await proof()
      setConfirm(null)
      if (next) await run(next)
    } catch (e) {
      setError((e as Error).message)
      setStepCode("")
    }
  }

  return (
    <>
      <PageHeader title="My account" description={`Signed in as ${me?.account?.username ?? ""}. Keep at least two sign-in methods, so a lost key does not lock you out.`} />
      <ErrorNote message={error} />
      <div className="grid gap-6">
        {me?.mfa?.password && (
          <Section title="Password" description="You need your current password, and you are signed out everywhere else."
            action={<Button size="sm" variant="outline" onClick={() => { setDone(false); void guarded(async () => { setPw({ current: "", new: "", again: "" }) }) }}><KeyRound /> Change password</Button>}>
            {done && <p role="status" className="text-success text-sm">Your password is changed.</p>}
          </Section>
        )}
        <Section title="Passkeys" description="Phishing-resistant. A passkey with PIN or fingerprint counts as two factors."
          action={<Button size="sm" onClick={() => void guarded(async () => { setName(""); setAdding(true) })}><Plus /> Add passkey</Button>}>
          {me?.mfa?.passkeys.length ? (
            <Table>
              <TableHeader><TableRow><TableHead>Name</TableHead><TableHead>Added</TableHead><TableHead>Last used</TableHead><TableHead /></TableRow></TableHeader>
              <TableBody>
                {me.mfa.passkeys.map((p) => (
                  <TableRow key={p.id}>
                    <TableCell className="font-medium"><Fingerprint className="text-muted-foreground mr-2 inline size-4" />{p.name}</TableCell>
                    <TableCell>{fmtDate(p.created_at)}</TableCell>
                    <TableCell>{p.last_used ? fmtTime(p.last_used) : "Never"}</TableCell>
                    <TableCell className="text-right">
                      <Button variant="ghost" size="icon" aria-label={`Remove ${p.name}`}
                        onClick={() => void guarded(() => api.post("/api/auth/passkey/remove", { id: p.id }))}>
                        <Trash2 />
                      </Button>
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          ) : <Empty>No passkeys yet.</Empty>}
        </Section>

        {!isAdmin && (
          <Section title="Authenticator app" description="Six-digit codes from an app such as Microsoft Authenticator."
            action={me?.mfa?.totp
              ? <Button variant="outline" size="sm" onClick={() => void guarded(() => api.post("/api/auth/totp/remove"))}><Trash2 /> Remove</Button>
              : <Button size="sm" onClick={() => void guarded(async () => setTotp(await api.post("/api/auth/totp/setup")))}><Smartphone /> Set up</Button>}>
            <div className="flex items-center gap-3 text-sm">
              <StatusBadge status={me?.mfa?.totp ? "active" : "ended"} label={me?.mfa?.totp ? "On" : "Off"} />
              <span className="text-muted-foreground">Each code works once and only for 30 seconds.</span>
            </div>
          </Section>
        )}

        <Section title="Recent changes" description="Every change to your sign-in methods. If you don't recognise one, report it to the service desk at once.">
          {me?.mfa?.history.length ? (
            <Table>
              <TableHeader><TableRow><TableHead>When</TableHead><TableHead>What</TableHead><TableHead>By</TableHead></TableRow></TableHeader>
              <TableBody>
                {me.mfa.history.map((h, i) => (
                  <TableRow key={i}><TableCell>{fmtTime(h.at)}</TableCell><TableCell>{h.what}</TableCell><TableCell>{h.by}</TableCell></TableRow>
                ))}
              </TableBody>
            </Table>
          ) : <Empty>No changes yet.</Empty>}
        </Section>
        <p className="text-muted-foreground text-sm">
          Lost every sign-in method? Show your ID at the service desk. You get a one-time enrolment code, and your old methods stop working.
        </p>
      </div>

      <Dialog open={!!confirm} onOpenChange={(o) => !o && setConfirm(null)}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Confirm it's you</DialogTitle>
            <DialogDescription>Before you change how you sign in, prove one of your current methods again.</DialogDescription>
          </DialogHeader>
          <div className="grid gap-4">
            <ErrorNote message={error} />
            {!!me?.mfa?.passkeys.length && (
              <>
                <Button onClick={() => void confirmed(() => confirmWithPasskey())}><Fingerprint /> Use your passkey</Button>
                <Button variant="outline" onClick={() => void confirmed(() => confirmWithPasskey(true))}><QrCode /> Scan a QR code with your phone</Button>
              </>
            )}
            {!isAdmin && me?.mfa?.totp && (
              <div className="grid justify-items-center gap-2">
                <Label>Or a code from your authenticator app</Label>
                <InputOTP maxLength={6} value={stepCode} onChange={setStepCode} inputMode="numeric"
                  onComplete={(v: string) => void confirmed(() => api.post("/api/auth/reauth/totp", { code: v }))}>
                  <InputOTPGroup>{[0, 1, 2, 3, 4, 5].map((i) => <InputOTPSlot key={i} index={i} />)}</InputOTPGroup>
                </InputOTP>
              </div>
            )}
          </div>
        </DialogContent>
      </Dialog>

      <Dialog open={!!pw} onOpenChange={(o) => { if (!o) { setPw(null); setError(null) } }}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Change password</DialogTitle>
            <DialogDescription>At least 12 characters. A few unrelated words are easy to remember.</DialogDescription>
          </DialogHeader>
          {pw && (
            <form className="grid gap-4" onSubmit={(e) => { e.preventDefault(); void run(async () => { await api.post("/api/auth/password", { current: pw.current, new: pw.new }); setPw(null); setDone(true) }) }}>
              <ErrorNote message={error} />
              <input type="text" autoComplete="username" value={me?.account?.username ?? ""} readOnly hidden />
              {([["current", "Current password", "current-password"], ["new", "New password", "new-password"], ["again", "New password again", "new-password"]] as const).map(([k, label, auto]) => (
                <div key={k} className="grid gap-2"><Label htmlFor={`pw-${k}`}>{label}</Label>
                  <Input id={`pw-${k}`} type="password" autoComplete={auto} maxLength={200} value={pw[k]} onChange={(e) => setPw({ ...pw, [k]: e.target.value })} /></div>
              ))}
              {pw.again && pw.again !== pw.new && <p className="text-destructive text-sm">The two new passwords are not the same.</p>}
              <DialogFooter><Button type="submit" disabled={!pw.current || !pw.new || pw.new !== pw.again}>Change password</Button></DialogFooter>
            </form>
          )}
        </DialogContent>
      </Dialog>

      <Dialog open={adding} onOpenChange={setAdding}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Add a passkey</DialogTitle>
            <DialogDescription>Your browser will ask for your security key, PIN or fingerprint.</DialogDescription>
          </DialogHeader>
          <div className="grid gap-2">
            <Label htmlFor="pk">Name</Label>
            <Input id="pk" placeholder="e.g. YubiKey, work laptop" value={name} maxLength={60} onChange={(e) => setName(e.target.value)} />
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => void run(async () => { await registerPasskey(name || "Phone", true); setAdding(false) })}>
              <QrCode /> On your phone, with a QR code
            </Button>
            <Button onClick={() => void run(async () => { await registerPasskey(name || "Passkey"); setAdding(false) })}>
              <Fingerprint /> Continue
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      <Dialog open={!!totp} onOpenChange={(o) => !o && setTotp(null)}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Set up your authenticator app</DialogTitle>
            <DialogDescription>Scan the code, then type the six digits the app shows.</DialogDescription>
          </DialogHeader>
          {totp && (
            <div className="grid justify-items-center gap-4">
              <img src={totp.qr} alt="QR code for the authenticator app" className="size-48 rounded-md border bg-white p-1" />
              <code className="bg-muted rounded px-2 py-1 text-xs break-all">{totp.secret}</code>
              <InputOTP maxLength={6} value={code} onChange={setCode}
                onComplete={(v: string) => void run(async () => { await api.post("/api/auth/totp/confirm", { code: v }); setTotp(null); setCode("") })}>
                <InputOTPGroup>{[0, 1, 2, 3, 4, 5].map((i) => <InputOTPSlot key={i} index={i} />)}</InputOTPGroup>
              </InputOTP>
            </div>
          )}
        </DialogContent>
      </Dialog>
    </>
  )
}
