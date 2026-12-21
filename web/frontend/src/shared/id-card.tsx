import { useEffect, useState } from "react"
import { createPortal } from "react-dom"
import { UserRound } from "lucide-react"
import { cn } from "@/lib/utils"

// Mirrors what issued_card stores: the exact printed text, the site and the zone letters.
export type CardLayout = {
  card_no: string
  name: string
  design: string
  color: string
  kind: string
  org: string | null
  site: string
  zones: { letter: string; fill: string; ink: string }[]
  valid_to: string
  photo: string | null
  issuer: string
  return_to: string
}

// ISO/IEC 7810 ID-1 (CR80): 85.60 × 53.98 mm. Everything inside scales with the card's width (cqw),
// so the same component is a small preview on screen and exact size on the card printer.
const face = "relative aspect-[85.6/53.98] w-full overflow-hidden rounded-[3.7%/5.9%] bg-white text-[#11181F] shadow-sm ring-1 ring-black/10 [container-type:inline-size] print:rounded-none print:shadow-none print:ring-0"

function Watermark() {
  return (
    <div className="pointer-events-none absolute inset-0 flex items-center justify-center print:hidden">
      <span className="-rotate-[18deg] text-[11cqw] font-black tracking-[0.2em] text-black/[0.07]">PREVIEW</span>
    </div>
  )
}

export function CardFront({ layout, preview = true, className }: { layout: CardLayout; preview?: boolean; className?: string }) {
  return (
    <div className={cn(face, className)}>
      <div className="flex h-[17%] items-center justify-between px-[4.5cqw] text-white" style={{ background: layout.color }}>
        <span className="text-[4.4cqw] font-bold tracking-[0.12em]">SISAL</span>
        <span className="text-[3.2cqw] font-semibold tracking-[0.18em] uppercase">{layout.design}</span>
      </div>
      <div className="flex gap-[4cqw] px-[4.5cqw] pt-[4cqw]">
        <div className="flex aspect-[3/4] w-[25cqw] shrink-0 items-center justify-center overflow-hidden rounded-[1.2cqw] bg-slate-100 ring-1 ring-black/10">
          {layout.photo
            ? <img src={layout.photo} alt="" className="size-full object-cover" />
            : <div className="grid justify-items-center gap-[1cqw] text-slate-400">
                <UserRound className="size-[12cqw]" strokeWidth={1.25} />
                {preview && <span className="px-[1cqw] text-center text-[2.2cqw] leading-tight">No photo on file</span>}
              </div>}
        </div>
        <div className="flex min-w-0 flex-1 flex-col">
          <p className="text-[5.6cqw] leading-[1.1] font-bold break-words">{layout.name}</p>
          {layout.org && <p className="mt-[0.8cqw] truncate text-[3.3cqw] font-medium" style={{ color: layout.color }}>{layout.org}</p>}
          <dl className="mt-auto grid grid-cols-[auto_1fr] gap-x-[2.5cqw] gap-y-[0.6cqw] text-[2.9cqw]">
            <dt className="text-slate-500">Site</dt><dd className="font-medium">{layout.site}</dd>
            <dt className="text-slate-500">Card no</dt><dd className="font-mono font-semibold">{layout.card_no}</dd>
            <dt className="text-slate-500">Valid to</dt><dd className="font-semibold">{layout.valid_to}</dd>
          </dl>
        </div>
      </div>
      <div className="absolute right-[4.5cqw] bottom-[3.5cqw] left-[4.5cqw] flex items-end justify-between">
        <div className="flex gap-[1.2cqw]">
          {layout.zones.map((z) => (
            <span key={z.letter} className="flex size-[6.5cqw] items-center justify-center rounded-[1cqw] text-[4cqw] font-bold"
              style={{ background: z.fill, color: z.ink }}>{z.letter}</span>
          ))}
        </div>
        {layout.kind === "external" && (
          <span className="rounded-[1cqw] px-[1.8cqw] py-[0.6cqw] text-[2.6cqw] font-bold tracking-wider text-white uppercase" style={{ background: layout.color }}>
            External
          </span>
        )}
      </div>
      {preview && <Watermark />}
    </div>
  )
}

export function CardBack({ layout, preview = true, className }: { layout: CardLayout; preview?: boolean; className?: string }) {
  return (
    <div className={cn(face, className)}>
      <div className="h-[3cqw]" style={{ background: layout.color }} />
      <div className="flex h-[calc(100%-3cqw)] flex-col px-[5cqw] py-[4cqw] text-[2.8cqw] leading-snug">
        <p className="font-semibold">This card is personal and the property of the issuer.</p>
        <p className="mt-[1.5cqw] text-slate-600">Always carry it visibly on site. Do not lend it to anyone or let anyone in behind you.</p>
        <p className="mt-[1.5cqw] text-slate-600">Report a lost or stolen card at once in My SISAL, under Cards.</p>
        <p className="mt-[1.5cqw] text-slate-600">{layout.return_to}</p>
        <div className="mt-auto flex items-end justify-between border-t border-slate-200 pt-[1.5cqw]">
          <span className="text-[2.3cqw] text-slate-500">{layout.issuer}</span>
          <span className="font-mono text-[3cqw] font-semibold">{layout.card_no}</span>
        </div>
      </div>
      {preview && <Watermark />}
    </div>
  )
}

export function CardPreview({ layout, preview = true }: { layout: CardLayout; preview?: boolean }) {
  return (
    <div className="grid gap-4 sm:grid-cols-2">
      <figure className="grid gap-1.5"><CardFront layout={layout} preview={preview} /><figcaption className="text-muted-foreground text-center text-xs">Front</figcaption></figure>
      <figure className="grid gap-1.5"><CardBack layout={layout} preview={preview} /><figcaption className="text-muted-foreground text-center text-xs">Back</figcaption></figure>
    </div>
  )
}

/** Renders front and back as two CR80 pages and opens the print dialog once. Card printers
 *  (Zebra, Evolis, HID Fargo) take CR80 as the paper size; turn on duplex for both sides. */
export function PrintJob({ layout, onDone }: { layout: CardLayout | null; onDone: () => void }) {
  const [ready, setReady] = useState(false)
  useEffect(() => {
    if (!layout) return
    setReady(false)
    const done = () => { onDone(); window.removeEventListener("afterprint", done) }
    window.addEventListener("afterprint", done)
    const imgs = Array.from(document.querySelectorAll<HTMLImageElement>(".sisal-print img"))
    Promise.all(imgs.map((i) => (i.complete ? null : new Promise((r) => { i.onload = i.onerror = r })))).then(() => {
      setReady(true)
      requestAnimationFrame(() => window.print())
    })
    return () => window.removeEventListener("afterprint", done)
  }, [layout, onDone])
  if (!layout) return null
  return createPortal(
    <div className="sisal-print" data-ready={ready}>
      <div className="sisal-print-page"><CardFront layout={layout} preview={false} /></div>
      <div className="sisal-print-page"><CardBack layout={layout} preview={false} /></div>
    </div>,
    document.body,
  )
}
