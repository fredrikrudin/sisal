/** Small building blocks shared by every page, so headings, errors and status colours look the same everywhere. */

import type { ReactNode } from "react"
import { AlertCircle, Loader2 } from "lucide-react"
import { Alert, AlertDescription } from "@/components/ui/alert"
import { Badge } from "@/components/ui/badge"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { cn } from "@/lib/utils"

/** What a person's kind is called on the pages. */
export const PERSON_KIND: Record<string, string> = { employee: "Employee", external: "External", guest: "Guest" }

/** Title and description at the top of a page, with optional buttons on the right. */
export function PageHeader({ title, description, actions }: { title: string; description?: string; actions?: ReactNode }) {
  return (
    <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">{title}</h1>
        {description && <p className="text-muted-foreground mt-1 text-sm">{description}</p>}
      </div>
      {actions && <div className="flex gap-2">{actions}</div>}
    </div>
  )
}

/** Shown while the first data is on its way. */
export function Loading() {
  return (
    <div className="text-muted-foreground flex items-center gap-2 py-12 text-sm">
      <Loader2 className="size-4 animate-spin" /> Loading…
    </div>
  )
}

/** An error message. Shows nothing when there is no message, so it can always be placed on the page. */
export function ErrorNote({ message }: { message: string | null | undefined }) {
  if (!message) return null
  return (
    <Alert variant="destructive" className="mb-4">
      <AlertCircle />
      <AlertDescription>{message}</AlertDescription>
    </Alert>
  )
}

/** One number on an overview page. tone colours it when it needs attention. */
export function Stat({ label, value, hint, icon, tone }: {
  label: string; value: ReactNode; hint?: string; icon?: ReactNode; tone?: "warn" | "bad" | "good"
}) {
  return (
    <Card className="gap-2 py-5">
      <CardHeader className="flex flex-row items-center justify-between px-5">
        <CardDescription>{label}</CardDescription>
        <span className="text-muted-foreground [&_svg]:size-4">{icon}</span>
      </CardHeader>
      <CardContent className="px-5">
        <div className={cn("text-3xl font-semibold tabular-nums",
          tone === "warn" && "text-warning", tone === "bad" && "text-destructive", tone === "good" && "text-success")}>
          {value}
        </div>
        {hint && <p className="text-muted-foreground mt-1 text-xs">{hint}</p>}
      </CardContent>
    </Card>
  )
}

/** The colour for each status word from the API. Add a new status here; an unknown one gets the neutral look. */
const tones: Record<string, string> = {
  active: "bg-success/15 text-success border-success/30",
  approved: "bg-success/15 text-success border-success/30",
  allow: "bg-success/15 text-success border-success/30",
  online: "bg-success/15 text-success border-success/30",
  ok: "bg-success/15 text-success border-success/30",
  pending: "bg-warning/15 text-warning border-warning/30",
  ordered: "bg-warning/15 text-warning border-warning/30",
  produced: "bg-warning/15 text-warning border-warning/30",
  late: "bg-warning/15 text-warning border-warning/30",
  testing: "bg-warning/15 text-warning border-warning/30",
  denied: "bg-destructive/10 text-destructive border-destructive/30",
  deny: "bg-destructive/10 text-destructive border-destructive/30",
  blocked: "bg-destructive/10 text-destructive border-destructive/30",
  offline: "bg-destructive/10 text-destructive border-destructive/30",
  down: "bg-destructive/10 text-destructive border-destructive/30",
  failing: "bg-destructive/10 text-destructive border-destructive/30",
  away: "bg-destructive/10 text-destructive border-destructive/30",
  "catching up": "bg-warning/15 text-warning border-warning/30",
  "first sync": "bg-warning/15 text-warning border-warning/30",
  on_site: "bg-success/15 text-success border-success/30",
  expected: "bg-muted text-muted-foreground",
  missed: "bg-destructive/10 text-destructive border-destructive/30",
  sent: "bg-success/15 text-success border-success/30",
  failed: "bg-destructive/10 text-destructive border-destructive/30",
  waiting: "bg-warning/15 text-warning border-warning/30",
  ready: "bg-warning/15 text-warning border-warning/30",
  overdue: "bg-destructive/10 text-destructive border-destructive/30",
  used: "bg-success/15 text-success border-success/30",
  expired: "bg-muted text-muted-foreground",
  withdrawn: "bg-muted text-muted-foreground",
  stopped: "bg-destructive/10 text-destructive border-destructive/30",
  revoked: "bg-destructive/10 text-destructive border-destructive/30",
  ended: "bg-muted text-muted-foreground",
  pass: "bg-success/15 text-success border-success/30",
  warn: "bg-warning/15 text-warning border-warning/30",
  fail: "bg-destructive/10 text-destructive border-destructive/30",
  info: "bg-muted text-muted-foreground",
}

/** A status with its colour. label replaces the word that is shown, not the colour. */
export function StatusBadge({ status, label }: { status: string; label?: string }) {
  return (
    <Badge variant="outline" className={cn(!label && "capitalize", tones[status])}>
      {label ?? status}
    </Badge>
  )
}

/** A titled card on a page, with an optional button in the corner. */
export function Section({ title, description, children, action }: {
  title: string; description?: string; children: ReactNode; action?: ReactNode
}) {
  return (
    <Card>
      <CardHeader className="flex flex-row items-start justify-between gap-4">
        <div className="space-y-1.5">
          <CardTitle>{title}</CardTitle>
          {description && <CardDescription>{description}</CardDescription>}
        </div>
        {action}
      </CardHeader>
      <CardContent>{children}</CardContent>
    </Card>
  )
}

/** What a list says when it has no rows. */
export function Empty({ children }: { children: ReactNode }) {
  return <p className="text-muted-foreground py-6 text-center text-sm">{children}</p>
}

/** Why a card ended, in words. The API's own words are clear enough, but for one. */
export const endReason = (reason: string | null) => reason === "clearance" ? "clearance ended" : reason
