/** What the page for holders and the admin pages about API keys share. The rules are on the server (sisal_web/api_keys.py). */

import { useState } from "react"
import { Check, Copy } from "lucide-react"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { fmtDate, fmtTime } from "@/lib/use-api"

/** The access rights, in the same order as SCOPES on the server. calls: what they open in the API. personal: gives personal data. */
export const RIGHTS: Record<string, { label: string; text: string; calls: string; personal?: boolean }> = {
  verify: { label: "Check cards", text: "Is a card active, which zones it has, and may it open a door. Never a name or picture.", calls: "POST /card" },
  reason: { label: "See the reason", text: "Also why a card is not active. For staff systems only.", calls: "POST /card, the field result" },
  permit_clearance: { label: "Driver permit clearance", text: "Say that a person has passed or lost a level. For a training system.", calls: "POST /permit-clearance" },
  vehicles: { label: "Look up vehicles", text: "Does a car belong to a guest who may park. No names. For a barrier.", calls: "POST /vehicle" },
  guests: { label: "Read guests", text: "The list of guests with names, phone numbers and vehicles.", calls: "GET /guests, POST /vehicle", personal: true },
}

export type ApiKey = {
  id: number; name: string; own: boolean; scopes: string[]; sites: string[] | null; status: "active" | "expired" | "revoked"; valid_to: string | null
  created_at: string; reissued_at: string | null; old_until: string | null; last_used: string | null; calls: number
}

/** What every key can do, without any right. */
export const YES_NO = { label: "Card active, yes or no", text: "Is a card active? Only yes or no, also for a card that does not exist.", calls: "POST /active" }

/** The access rights as labels. The one that gives personal data stands out. */
export function Rights({ scopes }: { scopes: string[] }) {
  return <div className="flex flex-wrap gap-1"><Badge variant="outline">{YES_NO.label}</Badge>{scopes.map((s) => <Badge key={s} variant={RIGHTS[s]?.personal ? "outline" : "secondary"} className={RIGHTS[s]?.personal ? "text-warning border-warning/40" : ""}>{RIGHTS[s]?.label ?? s}</Badge>)}</div>
}

/** The access rights to choose among. Whoever ticks the reason also needs to check cards. */
export function RightBoxes({ all, scopes, onChange }: { all: string[]; scopes: string[]; onChange: (scopes: string[]) => void }) {
  function toggle(s: string, on: boolean) {
    const next = on ? [...scopes, s, ...(s === "reason" ? ["verify"] : [])] : scopes.filter((x) => x !== s && !(s === "verify" && x === "reason"))
    onChange(all.filter((x) => next.includes(x)))
  }
  return <>{all.map((s) => (
    <label key={s} className="flex items-start gap-3 text-sm">
      <input type="checkbox" className="accent-primary mt-0.5 size-4 shrink-0" checked={scopes.includes(s)} onChange={(e) => toggle(s, e.target.checked)} />
      <span><span className="font-medium">{RIGHTS[s]?.label ?? s}</span><span className="text-muted-foreground block">{RIGHTS[s]?.text}</span></span>
    </label>
  ))}</>
}

/** Where a key works. */
export const where = (sites: string[] | null) => sites?.join(", ") ?? "Every site"

/** When a key ends, and that an old one still works beside it. */
export function Ends({ k }: { k: ApiKey }) {
  return <>{k.valid_to ? fmtDate(k.valid_to) : "No end date"}{k.old_until && <div className="text-warning text-xs">Old key works until {fmtTime(k.old_until)}</div>}</>
}

/** Text that is shown once, such as a key or a link, with a button to copy it. */
export function Secret({ text, label }: { text: string; label: string }) {
  const [done, setDone] = useState(false)
  async function copy() {
    try { await navigator.clipboard.writeText(text); setDone(true); window.setTimeout(() => setDone(false), 2000) } catch { /* the text can be marked by hand */ }
  }
  return (
    <div className="grid gap-2">
      <code className="bg-muted rounded-md px-3 py-3 font-mono text-sm break-all select-all">{text}</code>
      <Button variant="outline" size="sm" className="justify-self-start" onClick={() => void copy()}>{done ? <Check /> : <Copy />} {done ? "Copied" : label}</Button>
    </div>
  )
}

/** A new key, which is never shown again. */
export function NewKey({ value }: { value: string }) {
  return (
    <div className="grid gap-3">
      <Secret text={value} label="Copy the key" />
      <p className="text-muted-foreground text-sm">Store it in your system's secret store, never in code, an address or a mail. It is sent as <code>Authorization: Bearer …</code></p>
    </div>
  )
}

/** How long the old key works beside a new one. The values are OVERLAP_HOURS on the server. */
export function Overlap({ value, onChange }: { value: number; onChange: (hours: number) => void }) {
  const choices: [number, string, string][] = [
    [24, "24 hours", "Time to put the new key in your system without a stop."],
    [168, "7 days", "When the change needs planning."],
    [0, "Stop it now", "Choose this if the key may have leaked. Your system stops until it has the new key."],
  ]
  return (
    <fieldset className="grid gap-2">
      <legend className="mb-2 text-sm font-medium">The old key works for</legend>
      {choices.map(([hours, title, text]) => (
        <label key={hours} className="flex items-start gap-3 rounded-md border p-3 text-sm has-checked:border-primary">
          <input type="radio" name="overlap" className="accent-primary mt-0.5 size-4 shrink-0" checked={value === hours} onChange={() => onChange(hours)} />
          <span><span className="font-medium">{title}</span><span className="text-muted-foreground block">{text}</span></span>
        </label>
      ))}
    </fieldset>
  )
}
