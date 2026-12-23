import { useEffect, useState, type CSSProperties } from "react"
import { createPortal } from "react-dom"
import "@fontsource/barlow/500.css"
import "@fontsource/barlow/600.css"
import "@fontsource/barlow/700.css"
import "@fontsource/barlow-condensed/600.css"
import "@fontsource/barlow-condensed/700.css"
import { VehicleSymbol } from "@/shared/vehicles"

/* The agreed SISAL ID card ("SISAL ID card" design: Main, Contractor, Back).
 * Portrait CR80, drawn at 204 × 324 px, which at 96 dpi is 53.98 × 85.6 mm: the same
 * component is the preview on screen (zoomed) and exact size on the card printer. */

/** What a driver permit gives, and the site or company that gave it. */
export type Permit = { owner: string; owner_name: string; levels: { code: string; name: string; vehicle?: string }[] }
/** One tile: the letter or a dash, its colours, and whether the person holds the zone. On a driver permit also the vehicle. */
export type ZoneTile = { mark: string; fill: string; ink: string; held: boolean; vehicle?: string }
/** Everything printed on a card, from card_layout() in repo.py. After the first print the server returns it frozen. */
export type CardLayout = {
  card_no: string
  name: string
  type: "employee" | "contractor" | "visitor" | "temporary" | "permit"
  guest?: boolean                     // no photo is taken of a guest: the photo area says GUEST
  parking?: string | null             // a guest's number plate, when they may park
  permit?: Permit | null              // driver permit: the levels given, shown where the zones are on an ID card
  band_text?: string
  label_color?: string                // when the band colour is too light for text on white
  design: string
  band: string
  tint: string
  label: string
  role: string
  site: string
  site_code: string
  valid_to: string
  valid_day: string
  valid_year: string
  zones: ZoneTile[]
  qr: { size: number; d: string }
  photo: string | null
  logo: string | null                 // card version of the company logo, embedded when printed
  logo_scale: number
  company: string
  check_host: string
  lost_phone: string
  return_to: string
}

/** Card size in design px. See the note at the top: at 96 dpi this is exactly CR80. */
export const W = 204
export const H = 324
const INK = "#11181f"
const GREY = "#8A949C"
const body = "Barlow, Arial, sans-serif"
const cond = "'Barlow Condensed', Arial, sans-serif"
const SILHOUETTE = "M0 250C2 206 26 184 78 176L78 152C62 138 54 116 54 88C54 48 72 26 102 26C132 26 150 48 150 88C150 116 142 138 126 152L126 176C178 184 202 206 204 250Z"

// Guilloche: 26 waves across the card, the same curve as in the design
const WAVES = (() => {
  let d = ""
  for (let k = 0; k < 26; k++)
    for (let x = 0; x <= 204; x += 6) {
      const y = 140 + (k - 12.5) * 10 * Math.cos(x / 65 + 0.6) + 12 * Math.sin(x / 24 + k / 5)
      d += (x ? "L" : "M") + x + " " + y.toFixed(1)
    }
  return d
})()

/** The outer style of a card side. On screen it has rounded corners and a shadow; for print it is the bare rectangle. */
const face = (zoom: number, rounded: boolean): CSSProperties => ({
  position: "relative", width: W, height: H, boxSizing: "border-box", overflow: "hidden", flex: "none",
  background: "#ffffff", color: INK, fontFamily: body, zoom,
  borderRadius: rounded ? 12 : 0, boxShadow: rounded ? "0 1px 3px rgb(0 0 0 / .12), 0 0 0 1px rgb(0 0 0 / .08)" : undefined,
})

/** The faded photo behind the card, a copy guard. Without a photo a silhouette is shown. */
function Ghost({ top, height, photo }: { top: number; height: number; photo: string | null }) {
  return (
    <div style={{ position: "absolute", left: 0, top, width: W, height, opacity: 0.14, filter: "grayscale(1) contrast(1.15)" }}>
      <svg aria-hidden="true" width={W} height={height} viewBox="0 0 204 250" preserveAspectRatio="xMidYMax slice" style={{ position: "absolute", left: 0, top: 0 }}>
        <path fill={INK} d={SILHOUETTE} />
      </svg>
      {photo && <img src={photo} alt="" style={{ position: "absolute", left: 0, top: 0, width: W, height, objectFit: "cover" }} />}
    </div>
  )
}

/** The QR code, drawn from the path the server made (qr_path() in repo.py). */
function Qr({ qr }: { qr: CardLayout["qr"] }) {
  return (
    <div style={{ position: "relative", zIndex: 2, width: 72, height: 72, boxSizing: "border-box", padding: 4, background: "#ffffff" }}>
      <svg role="img" aria-label="QR code for checking the card" width={64} height={64} viewBox={`0 0 ${qr.size} ${qr.size}`}
        shapeRendering="crispEdges" style={{ display: "block" }}>
        <path fill="#000000" d={qr.d} />
      </svg>
    </div>
  )
}

/** The five tiles A–E. A dash where the zone is not held; a divider only between two dashes. With a vehicle the letter is smaller, above the symbol. */
export function ZoneTiles({ zones, height = 40, size = 30 }: { zones: ZoneTile[]; height?: number; size?: number }) {
  return (
    <div style={{ display: "grid", gridTemplateColumns: "repeat(5, minmax(0, 1fr))", gap: 0, border: `1px solid ${GREY}` }}>
      {zones.map((z, i) => (
        <div key={i} style={{
          height, boxSizing: "border-box", display: "flex", flexDirection: "column", alignItems: "center", justifyContent: "center",
          borderLeft: i && ((!z.held && !zones[i - 1].held) || z.fill === zones[i - 1].fill) ? `1px solid ${GREY}` : 0,
          background: z.fill, color: z.ink, fontFamily: cond, fontWeight: 700,
          fontSize: z.vehicle ? size * 0.55 : size, lineHeight: `${z.vehicle ? size * 0.55 : size}px`,
        }}>{z.mark}<VehicleSymbol vehicle={z.vehicle} width={height * 0.76} /></div>
      ))}
    </div>
  )
}

/** Driver permit (proposal): the levels given, in five tiles where the ID card has its zones. */
export function permitTiles(p: Permit): ZoneTile[] {
  const t: ZoneTile[] = p.levels.slice(0, 5).map((x) => ({ mark: x.code, fill: "#F2B705", ink: "#14171A", held: true, vehicle: x.vehicle }))
  while (t.length < 5) t.push({ mark: "–", fill: "#ffffff", ink: GREY, held: false })
  return t
}

/** The colour of the band at the top of the card. */
function bandFill(l: Pick<CardLayout, "band">) {
  return l.band
}

const TEMP_RED = "#D0021B"

/** Temporary card: a red matrix of TEMPORARY and the end date over the whole front (Pezon 2026-12-22).
 *  It runs over the photo and name, so it cannot be cut away; the QR code sits above it and stays clean. */
function TempMatrix({ validTo }: { validTo: string }) {
  const d = new Date(validTo + "T00:00:00")
  const date = `${String(d.getDate()).padStart(2, "0")} ${d.toLocaleString("en-GB", { month: "short" }).toUpperCase()} ${d.getFullYear()}`
  const line = Array(4).fill(`TEMPORARY · ENDS ${date}`).join("   ·   ")
  const rows = Array.from({ length: 34 }, (_, i) => i)
  return (
    <svg aria-hidden="true" width={W} height={H} viewBox={`0 0 ${W} ${H}`}
      style={{ position: "absolute", left: 0, top: 0, zIndex: 1, pointerEvents: "none", mixBlendMode: "multiply" }}>
      <g transform={`rotate(-30 ${W / 2} ${H / 2})`} fill={TEMP_RED} fillOpacity={0.3}
        style={{ fontFamily: cond, fontSize: 7.5, fontWeight: 700, letterSpacing: 0.6 }}>
        {rows.map((i) => (
          <text key={i} x={-260 + (i % 2) * 40} y={-60 + i * 14}>{line}</text>
        ))}
      </g>
    </svg>
  )
}

/** Where other cards have the photo: GUEST across the whole width, taller when there is no car below it. With parking also the car and its number plate, readable through a windscreen. */
function GuestMark({ plate }: { plate?: string | null }) {
  return (
    <div style={{ display: "flex", flexDirection: "column", alignItems: "center", gap: 6, color: INK }}>
      <div style={{ fontFamily: cond, fontSize: 40, lineHeight: "40px", fontWeight: 700, transform: plate ? undefined : "scaleY(1.9)" }}>GUEST</div>
      {plate && (
        <>
          <svg role="img" aria-label="Parking allowed" width={62} height={34} viewBox="0 0 62 34">
            <path fill={INK} fillRule="evenodd" d="M4 27C2 27 1 26 1 24V19C1 16 3 14 6 13.5L14 12L22 4C23.5 2.5 25 2 27 2H39C41 2 42.5 2.7 44 4L51 12L56 13.5C59 14.5 61 16.5 61 20V24C61 26 60 27 58 27H55A7 7 0 0 0 41 27H21A7 7 0 0 0 7 27ZM19 12H31V6H27C26 6 25 6.3 24.3 7ZM34 12H46L41.5 7C40.8 6.3 40 6 39 6H34Z" />
            <circle cx={14} cy={27} r={5} fill={INK} /><circle cx={48} cy={27} r={5} fill={INK} />
          </svg>
          <div style={{ background: "#ffffff", border: `1.5px solid ${INK}`, borderRadius: 3, padding: "1px 5px", fontFamily: cond,
            fontSize: plate.length > 8 ? 15 : 20, lineHeight: "22px", fontWeight: 700, letterSpacing: 0.5, whiteSpace: "nowrap" }}>{plate}</div>
        </>
      )}
    </div>
  )
}

/** Company in the band: the logo when there is one (same scale as on the web pages), else the name. */
export function BandLogo({ layout: l }: { layout: Pick<CardLayout, "logo" | "logo_scale" | "company"> }) {
  if (!l.logo)
    return <div style={{ fontSize: 14, lineHeight: "16px", fontWeight: 700, whiteSpace: "nowrap", overflow: "hidden" }}>{l.company}</div>
  const h = (20 * (l.logo_scale ?? 100)) / 100
  return <img src={l.logo} alt={l.company} style={{ display: "block", height: h, width: "auto", maxWidth: 120, objectFit: "contain", objectPosition: "left" }} />
}

/** The front of any card type. zoom is for the screen; print uses 1. */
export function CardFront({ layout: l, zoom = 1, rounded = true }: { layout: CardLayout; zoom?: number; rounded?: boolean }) {
  const temp = l.type === "temporary"
  return (
    <div style={face(zoom, rounded)} data-card-face="front">
      <Ghost top={44} height={280} photo={l.photo} />
      <svg aria-hidden="true" width={W} height={280} viewBox="0 0 204 280" style={{ position: "absolute", left: 0, top: 44 }}>
        <path d={WAVES} fill="none" stroke={l.tint} strokeWidth={0.5} />
      </svg>
      <div style={{ position: "relative", height: 44, boxSizing: "border-box", padding: "0 12px", background: bandFill(l), color: l.band_text ?? "#ffffff",
        display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
        <div style={{ display: "flex", flexDirection: "column", gap: 1, minWidth: 0 }}>
          <BandLogo layout={l} />
          <div style={{ fontSize: 9, lineHeight: "12px", fontWeight: 600 }}>{l.site}</div>
        </div>
        <div style={{ fontFamily: cond, fontSize: 28, lineHeight: "28px", fontWeight: 700, letterSpacing: 1 }}>{l.site_code}</div>
      </div>
      <div style={{ position: "relative", display: "flex", gap: 10, padding: "10px 12px 0" }}>
        <div style={{ width: 98, height: 130, flex: "none", background: "#d5dde3", color: "#34424e", display: "flex",
          alignItems: "center", justifyContent: "center", fontSize: 9, fontWeight: 600, overflow: "hidden" }}>
          {l.photo ? <img src={l.photo} alt="" style={{ width: 98, height: 130, objectFit: "cover" }} />
            : l.guest ? <GuestMark plate={l.parking} /> : "Photo"}
        </div>
        <div style={{ width: 72, height: 130, display: "flex", flexDirection: "column", justifyContent: "space-between" }}>
          <div>
            <div style={{ fontSize: 8, lineHeight: "10px", fontWeight: 600, color: temp ? TEMP_RED : undefined }}>Valid to {l.valid_day}</div>
            <div style={{ fontFamily: cond, fontSize: 36, lineHeight: "36px", fontWeight: 700, color: temp ? TEMP_RED : undefined }}>{l.valid_year}</div>
          </div>
          <Qr qr={l.qr} />
        </div>
      </div>
      <div style={{ position: "relative", padding: "9px 12px 0" }}>
        <h1 style={{ margin: 0, fontSize: 22, lineHeight: "25px", fontWeight: 700, whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>{l.name}</h1>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline", gap: 6, fontSize: 10, lineHeight: "14px", fontWeight: 600 }}>
          <span style={{ whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>{l.role}</span>
          <span style={{ fontWeight: 700, color: temp ? TEMP_RED : l.label_color ?? l.band, whiteSpace: "nowrap" }}>{l.label}</span>
        </div>
      </div>
      <div style={{ position: "absolute", left: 12, right: 12, bottom: 12 }}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline", paddingBottom: 3 }}>
          <span style={{ fontSize: 9, lineHeight: "14px", fontWeight: 600, whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis", maxWidth: 110 }}>
            {l.permit ? `Driver permit · ${l.permit.owner_name}` : "Access zones"}</span>
          <span style={{ fontFamily: cond, fontSize: 14, lineHeight: "14px", fontWeight: 700, letterSpacing: 0.5 }}>{l.card_no}</span>
        </div>
        <ZoneTiles zones={l.permit ? permitTiles(l.permit) : l.zones} />
      </div>
      {temp && <TempMatrix validTo={l.valid_to} />}
    </div>
  )
}

const p11: CSSProperties = { fontSize: 11, lineHeight: "15px", fontWeight: 500 }
const block: CSSProperties = { display: "flex", flexDirection: "column", gap: 3 }

/** The back: how to check and wear the card, or what each driver permit level means. Four or five levels are
 *  set tighter, and a long name is then cut, so that the return address always has room. */
export function CardBack({ layout: l, zoom = 1, rounded = true }: { layout: CardLayout; zoom?: number; rounded?: boolean }) {
  const tight = (l.permit?.levels.length ?? 0) > 3
  const text: CSSProperties = tight ? { ...p11, fontSize: 10, lineHeight: "13px" } : p11
  return (
    <div style={face(zoom, rounded)} data-card-face="back">
      <Ghost top={0} height={H} photo={l.photo} />
      <div style={{ position: "relative", width: W, height: H, boxSizing: "border-box", padding: tight ? "13px 14px 11px" : "18px 14px 14px",
        display: "flex", flexDirection: "column", justifyContent: "space-between" }}>
        <div style={block}>
          <h1 style={{ margin: 0, fontSize: 15, lineHeight: "18px", fontWeight: 700 }}>Check this card</h1>
          <div style={text}>Scan the code on the front. The page must say Active and show the same card number. It must open at {l.check_host}.</div>
        </div>
        {l.permit ? (
          <div style={{ ...block, gap: tight ? 1 : 3 }}>
            <div style={{ ...p11, fontWeight: 700 }}>May drive, at {l.permit.owner_name}</div>
            {l.permit.levels.map((x) => (
              <div key={x.code} style={{ ...text, display: "flex", alignItems: "center", gap: 6 }}>
                <span style={{ fontFamily: cond, fontWeight: 700, minWidth: 14 }}>{x.code}</span>
                <VehicleSymbol vehicle={x.vehicle} width={21} />
                <span style={tight ? { whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" } : undefined}>{x.name}</span>
              </div>
            ))}
            <div style={{ ...p11, fontSize: 9, lineHeight: "12px" }}>Valid with your ID card. Opens no doors.</div>
          </div>
        ) : (
        <div style={block}>
          <div style={{ ...p11, fontWeight: 700 }}>When you wear it</div>
          <div style={p11}>Keep it visible on site and out of sight elsewhere. Never lend it.</div>
        </div>
        )}
        <div style={{ ...block, padding: "9px 10px", background: INK, color: "#ffffff" }}>
          <div style={{ fontSize: 10, lineHeight: "13px", fontWeight: 600 }}>Lost card? Report it now</div>
          <div style={{ fontFamily: cond, fontSize: 20, lineHeight: "23px", fontWeight: 700 }}>{l.lost_phone}</div>
        </div>
        <div style={block}>
          <div style={{ ...p11, fontWeight: 700 }}>Found it?</div>
          <div style={text}>Send it to {l.return_to}. The card belongs to {l.company}.</div>
        </div>
      </div>
    </div>
  )
}

/** Front and back side by side on screen. */
export function CardPreview({ layout, zoom = 1.15 }: { layout: CardLayout; zoom?: number }) {
  return (
    <div className="flex flex-wrap justify-center gap-6">
      <figure className="grid justify-items-center gap-1.5"><CardFront layout={layout} zoom={zoom} />
        <figcaption className="text-muted-foreground text-xs">Front, preview</figcaption></figure>
      <figure className="grid justify-items-center gap-1.5"><CardBack layout={layout} zoom={zoom} />
        <figcaption className="text-muted-foreground text-xs">Back</figcaption></figure>
    </div>
  )
}

/** Renders front and back as two CR80 portrait pages and opens the print dialog once. Card printers
 *  (Zebra, Evolis, HID Fargo) take CR80 as the paper size; turn on duplex for both sides. */
export function PrintJob({ layout, onDone }: { layout: CardLayout | null; onDone: () => void }) {
  const [ready, setReady] = useState(false)
  useEffect(() => {
    if (!layout) return
    setReady(false)
    const done = () => { onDone(); window.removeEventListener("afterprint", done) }
    window.addEventListener("afterprint", done)
    const imgs = Array.from(document.querySelectorAll<HTMLImageElement>(".sisal-print img"))
    Promise.all([document.fonts.ready, ...imgs.map((i) => (i.complete ? null : new Promise((r) => { i.onload = i.onerror = r })))]).then(() => {
      setReady(true)
      requestAnimationFrame(() => window.print())
    })
    return () => window.removeEventListener("afterprint", done)
  }, [layout, onDone])
  if (!layout) return null
  return createPortal(
    <div className="sisal-print" data-ready={ready}>
      <div className="sisal-print-page"><CardFront layout={layout} rounded={false} /></div>
      <div className="sisal-print-page"><CardBack layout={layout} rounded={false} /></div>
    </div>,
    document.body,
  )
}
