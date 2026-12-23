import { useEffect, useState } from "react"
import { useParams } from "react-router"
import { api } from "@/lib/api"
import { VehicleSymbol } from "@/shared/vehicles"
import { permitTiles, ZoneTiles, type Permit, type ZoneTile } from "@/shared/id-card"

/* What anyone sees after scanning the QR code on a card ("ScanActive" and "ScanInactive" in the
 * agreed design). No sign-in. Never the name, the photo or why a card is not active. */

type Scan = {
  active: boolean; card_no: string | null; checked_at: string; security_phone: string
  site?: string; zones?: ZoneTile[]; staff_url?: string
  kind?: "id" | "permit"; permit?: Pick<Permit, "owner_name" | "levels">
}

const cond = "'Barlow Condensed', Arial, sans-serif"
/** When the card was checked, as readable text. */
const checked = (iso: string) => {
  const d = new Date(iso)
  return `${d.getDate()} ${d.toLocaleString("en-GB", { month: "short" })} ${d.getFullYear()}, ${d.toLocaleTimeString("en-GB")}`
}

export function ScanPage() {
  const { ref = "" } = useParams()
  const [scan, setScan] = useState<Scan | null>(null)
  const [err, setErr] = useState<string | null>(null)
  useEffect(() => { api.get<Scan>(`/api/scan/${encodeURIComponent(ref)}`).then(setScan, (e) => setErr((e as Error).message)) }, [ref])

  const page = "mx-auto flex min-h-svh max-w-[390px] flex-col bg-white text-[#11181f]"
  if (!scan && !err) return <div className={page} style={{ fontFamily: "Barlow, Arial, sans-serif" }} />
  const ok = !!scan?.active
  return (
    <main className={page} style={{ fontFamily: "Barlow, Arial, sans-serif" }}>
      <div className="flex flex-col gap-[18px] px-7 pt-[72px] pb-9 text-white" style={{ background: ok ? "#14693c" : "#a81e1e" }}>
        <svg aria-hidden="true" width="72" height="72" viewBox="0 0 72 72" fill="none" stroke="#ffffff" strokeWidth="7">
          {ok ? <><circle cx="36" cy="36" r="31" /><path d="M21 37l11 11 20-23" /></>
              : <><path d="M24 5h24l19 19v24L48 67H24L5 48V24z" /><path d="M25 25l22 22M47 25L25 47" /></>}
        </svg>
        <h1 className="m-0 text-[60px] leading-[62px] font-bold">{ok ? "Active" : "Not active"}</h1>
        <div className="text-lg leading-[26px] font-semibold">{scan ? `Checked ${checked(scan.checked_at)}` : err}</div>
      </div>
      <div className="flex flex-1 flex-col gap-8 px-7 pt-8 pb-7">
        <div className="flex flex-col gap-1.5">
          <div className="text-[17px] leading-6 font-semibold">Card number</div>
          <div className="text-[48px] leading-[50px] font-bold tracking-[1px]" style={{ fontFamily: cond }}>{scan?.card_no ?? "Unknown"}</div>
        </div>
        {ok && scan?.permit ? (
          <>
            <div className="flex flex-col gap-2.5">
              <div className="text-[17px] leading-6 font-semibold">Driver permit, {scan.permit.owner_name}</div>
              <ZoneTiles zones={permitTiles({ owner: "", ...scan.permit })} height={76} size={46} />
              <ul className="text-[15px] leading-6">{scan.permit.levels.map((x) => (
                <li key={x.code} className="flex items-center gap-2"><b className="min-w-4" style={{ fontFamily: cond }}>{x.code}</b><VehicleSymbol vehicle={x.vehicle} width={30} /> {x.name}</li>))}</ul>
            </div>
            <div className="text-[17px] leading-[25px] font-medium">Valid only together with the person's ID card. It opens no doors.</div>
            {scan.staff_url && (
              <a href={scan.staff_url} className="mt-auto flex min-h-[52px] items-center justify-center border-2 border-[#11181f] text-lg font-bold text-[#11181f] no-underline hover:text-[#12407f]">
                Staff: show photo
              </a>
            )}
          </>
        ) : ok && scan?.zones ? (
          <>
            <div className="flex flex-col gap-2.5">
              <div className="text-[17px] leading-6 font-semibold">Zones right now, {scan.site}</div>
              <ZoneTiles zones={scan.zones} height={76} size={46} />
            </div>
            <div className="text-[17px] leading-[25px] font-medium">Compare the number with the card, and the photo with the person.</div>
            {scan.staff_url && (
              <a href={scan.staff_url} className="mt-auto flex min-h-[52px] items-center justify-center border-2 border-[#11181f] text-lg font-bold text-[#11181f] no-underline hover:text-[#12407f]">
                Staff: show photo
              </a>
            )}
          </>
        ) : (
          <>
            <div className="flex flex-col gap-2.5">
              <div className="text-[26px] leading-8 font-bold">This card gives no access</div>
              <div className="text-[17px] leading-[25px] font-medium">Don’t let the person in with this card. Call security, and leave the rest to them.</div>
            </div>
            {scan?.security_phone && (
              <a href={`tel:${scan.security_phone.replace(/[^+\d]/g, "")}`} className="mt-auto flex min-h-[60px] items-center justify-center bg-[#11181f] text-xl font-bold text-white no-underline">
                Call security {scan.security_phone}
              </a>
            )}
          </>
        )}
      </div>
    </main>
  )
}
