/** Issuing a one-time enrolment code after an ID check. */

import { useState } from "react"
import { KeyRound } from "lucide-react"
import { Alert, AlertDescription } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Label } from "@/components/ui/label"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { api } from "@/lib/api"
import { fmtTime } from "@/lib/use-api"
import { ErrorNote } from "@/shared/bits"
import { IdentityCheck } from "./identity"

/** A sign-in account as listed on a person. code_pending: a code has been issued and still works. */
export type PersonAccount = { username: string; kind: string; status: string; passkeys: number; totp: boolean; code_pending: boolean }

/** At the service desk, after checking an ID document: a one-time code to register a sign-in method.
 *  The code is shown once and never again. It is valid 30 minutes and works only for this account. */
export function EnrolmentDialog({ personId, name, account, onClose, onIssued }: {
  personId: number; name: string; account: PersonAccount | null; onClose: () => void; onIssued: () => void
}) {
  const [idCheck, setIdCheck] = useState("")
  const [err, setErr] = useState<string | null>(null)
  const [issued, setIssued] = useState<{ code: string; expires_at: string; where: string } | null>(null)
  const hasFactor = !!account && (account.passkeys > 0 || account.totp)
  const purpose = hasFactor ? "recovery" : "first"

  function close() { setIdCheck(""); setErr(null); setIssued(null); onClose() }
  async function issue() {
    setErr(null)
    try {
      setIssued(await api.post(`/api/admin/people/${personId}/enrolment`, { username: account!.username, id_check: idCheck, purpose }))
      onIssued()
    } catch (e) { setErr((e as Error).message) }
  }

  return (
    <Dialog open={!!account} onOpenChange={(o) => !o && close()}>
      <DialogContent className="max-h-[92vh] overflow-y-auto sm:max-w-3xl">
        <DialogHeader>
          <DialogTitle>{hasFactor ? "Replace lost sign-in methods" : "Issue an enrolment code"}</DialogTitle>
          <DialogDescription>
            For {name} ({account?.username}). Do this only with the person in front of you, after you have checked their ID.
          </DialogDescription>
        </DialogHeader>
        {issued ? (
          <div className="grid gap-3">
            <p className="text-sm">Give this code to {name} in person. It is shown only once.</p>
            <code className="bg-muted rounded-md px-3 py-3 text-center font-mono text-xl tracking-wider select-all">{issued.code}</code>
            <p className="text-muted-foreground text-sm">
              Valid until {fmtTime(issued.expires_at)}, once. They open {issued.where}, choose "Use your enrolment code", and register a
              {account?.kind === "admin" ? " passkey" : " passkey or an authenticator app"}.
            </p>
            <DialogFooter><Button onClick={close}>Done</Button></DialogFooter>
          </div>
        ) : (
          <div className="grid gap-4">
            <IdentityCheck personId={personId} />
            <ErrorNote message={err} />
            {hasFactor && (
              <Alert variant="destructive"><AlertDescription>
                When the code is used, every passkey and authenticator app on this account stops working, and every session ends.
              </AlertDescription></Alert>
            )}
            <div className="grid gap-2">
              <Label>ID document you checked</Label>
              <Select value={idCheck} onValueChange={setIdCheck}>
                <SelectTrigger className="w-full"><SelectValue placeholder="Choose" /></SelectTrigger>
                <SelectContent>
                  <SelectItem value="passport">Passport</SelectItem>
                  <SelectItem value="national_id">National ID card</SelectItem>
                  <SelectItem value="driving_licence">Driving licence</SelectItem>
                </SelectContent>
              </Select>
            </div>
            <DialogFooter><Button disabled={!idCheck} onClick={() => void issue()}><KeyRound /> Issue code</Button></DialogFooter>
          </div>
        )}
      </DialogContent>
    </Dialog>
  )
}
