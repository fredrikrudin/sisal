/** Company name and logo, for the pages and the sign-in form. */

import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react"
import { api } from "./api"

/** The answer from GET /api/branding. */
export type Branding = {
  company: string
  scale: number                       // 50–100 %, the same on the web and on the card
  card_style: "white" | "colour"
  logo: { version: string; width: number; height: number; updated_by: string; updated_at: string } | null
}

/** Logo heights at 100 %. Both come from the same trimmed picture, so they match. */
export const WEB_LOGO_HEIGHT = 32     // px on the pages
export const CARD_LOGO_BOX = { width: 120, height: 20 }   // design px in the card band

const Ctx = createContext<{ branding: Branding | null; reload: () => Promise<void> }>({ branding: null, reload: async () => {} })

/** Loads the branding once. If it fails, the pages work without a logo. */
export function BrandingProvider({ children }: { children: ReactNode }) {
  const [branding, setBranding] = useState<Branding | null>(null)
  const reload = useCallback(async () => { setBranding(await api.get<Branding>("/api/branding")) }, [])
  useEffect(() => { reload().catch(() => undefined) }, [reload])
  return <Ctx.Provider value={{ branding, reload }}>{children}</Ctx.Provider>
}

/** The branding (null until loaded), and reload() after a change. */
export const useBranding = () => useContext(Ctx)

/** The address of a logo version. The version in it lets the browser keep the picture for good. */
export const logoUrl = (b: Branding, variant: "web" | "card" | "card-white") =>
  b.logo ? `/api/branding/logo/${variant}.png?v=${b.logo.version}` : null

/** The company logo for the pages, at the shared scale. Renders nothing without a logo. */
export function CompanyLogo({ branding, scale, className }: { branding?: Branding | null; scale?: number; className?: string }) {
  const { branding: ctx } = useBranding()
  const b = branding ?? ctx
  if (!b?.logo) return null
  const h = (WEB_LOGO_HEIGHT * (scale ?? b.scale)) / 100
  return <img src={logoUrl(b, "web")!} alt={b.company} className={className} style={{ height: h, width: "auto", maxWidth: h * 4 }} />
}
