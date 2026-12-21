import { useState } from "react"
import { Fingerprint, Plus, Smartphone, Trash2 } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { InputOTP, InputOTPGroup, InputOTPSlot } from "@/components/ui/input-otp"
import { Label } from "@/components/ui/label"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { api } from "@/lib/api"
import { useAuth } from "@/lib/auth"
import { fmtDate, fmtTime } from "@/lib/use-api"
import { registerPasskey } from "@/lib/webauthn"
import { Empty, ErrorNote, PageHeader, Section, StatusBadge } from "./bits"

export function SecurityPage() {
  const { me, refresh } = useAuth()
  const [error, setError] = useState<string | null>(null)
  const [adding, setAdding] = useState(false)
  const [name, setName] = useState("")
  const [totp, setTotp] = useState<{ secret: string; qr: string } | null>(null)
  const [code, setCode] = useState("")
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

  return (
    <>
      <PageHeader title="Sign-in and security" description="Your second factors. Keep at least two, so a lost key does not lock you out." />
      <ErrorNote message={error} />
      <div className="grid gap-6">
        <Section title="Passkeys" description="Phishing-resistant. A passkey with PIN or fingerprint counts as two factors."
          action={<Button size="sm" onClick={() => { setName(""); setAdding(true) }}><Plus /> Add passkey</Button>}>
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
                        onClick={() => void run(() => api.post("/api/auth/passkey/remove", { id: p.id }))}>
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
              ? <Button variant="outline" size="sm" onClick={() => void run(() => api.post("/api/auth/totp/remove"))}><Trash2 /> Remove</Button>
              : <Button size="sm" onClick={() => void run(async () => setTotp(await api.post("/api/auth/totp/setup")))}><Smartphone /> Set up</Button>}>
            <div className="flex items-center gap-3 text-sm">
              <StatusBadge status={me?.mfa?.totp ? "active" : "ended"} label={me?.mfa?.totp ? "On" : "Off"} />
              <span className="text-muted-foreground">Each code works once and only for 30 seconds.</span>
            </div>
          </Section>
        )}
      </div>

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
