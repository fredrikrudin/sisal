/** Settings: company name, logo and its scale. Server side: sisal_web/branding.py. */

import { useEffect, useRef, useState } from "react"
import { ImageUp, Save, Trash2 } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { api } from "@/lib/api"
import { CompanyLogo, logoUrl, useBranding, type Branding } from "@/lib/branding"
import { fmtTime } from "@/lib/use-api"
import { ErrorNote, Loading, PageHeader, Section } from "@/shared/bits"
import { BandLogo } from "@/shared/id-card"

const BANDS = [["Employee", "#12407F"], ["Contractor", "#A33B00"], ["Visitor", "#3A3F45"]] as const

/** Company name and logo, with one scale that sets the size on the web pages and on the card. */
export function BrandingPage() {
  const { branding, reload } = useBranding()
  const [draft, setDraft] = useState<Branding | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const file = useRef<HTMLInputElement>(null)
  useEffect(() => { if (branding) setDraft(branding) }, [branding])
  if (!draft || !branding) return <Loading />
  const dirty = draft.company !== branding.company || draft.scale !== branding.scale || draft.card_style !== branding.card_style

  async function act(fn: () => Promise<unknown>) {
    setErr(null)
    setBusy(true)
    try { await fn(); await reload() } catch (e) { setErr((e as Error).message) } finally { setBusy(false) }
  }
  function upload(f: File | undefined) {
    if (!f) return
    if (f.size > 2 * 1024 * 1024) return setErr("The logo must be at most 2 MB")
    const reader = new FileReader()
    reader.onload = () => void act(() => api.post("/api/settings/branding/logo", { image: String(reader.result) }))
    reader.readAsDataURL(f)
    if (file.current) file.current.value = ""
  }
  const cardLogo = logoUrl(branding, draft.card_style === "white" ? "card-white" : "card")

  return (
    <>
      <PageHeader title="Company and logo" description="Shown on the sign-in pages, in the menu, and on every card printed from now on. Printed cards keep the logo they were printed with." />
      <ErrorNote message={err} />
      <div className="grid gap-6 lg:grid-cols-2">
        <Section title="Logo" description="PNG, JPEG or WebP, up to 2 MB. A transparent PNG works best. Empty margins are cut away, and SISAL makes the web and card versions itself."
          action={
            <div className="flex gap-2">
              <input ref={file} type="file" accept="image/png,image/jpeg,image/webp" className="hidden" onChange={(e) => upload(e.target.files?.[0])} />
              <Button size="sm" disabled={busy} onClick={() => file.current?.click()}><ImageUp /> {branding.logo ? "Replace" : "Upload"}</Button>
              {branding.logo && <Button size="sm" variant="outline" disabled={busy} onClick={() => void act(() => api.post("/api/settings/branding/logo/delete"))}><Trash2 /> Delete</Button>}
            </div>
          }>
          {branding.logo ? (
            <div className="grid gap-1 text-sm">
              <div className="bg-muted/40 flex min-h-20 items-center rounded-md border p-4"><CompanyLogo branding={draft} /></div>
              <p className="text-muted-foreground text-xs">
                {branding.logo.width} × {branding.logo.height} px after trimming. Uploaded by {branding.logo.updated_by}, {fmtTime(branding.logo.updated_at)}.
              </p>
            </div>
          ) : <p className="text-muted-foreground text-sm">No logo. The company name is shown instead.</p>}
        </Section>

        <Section title="Name and size">
          <div className="grid gap-4">
            <div className="grid gap-2">
              <Label htmlFor="company">Company name</Label>
              <Input id="company" value={draft.company} maxLength={40} onChange={(e) => setDraft({ ...draft, company: e.target.value })} />
              <p className="text-muted-foreground text-xs">Used as the logo's text alternative, on the back of the card, and in the band when there is no logo.</p>
            </div>
            <div className="grid gap-2">
              <Label htmlFor="scale">Logo size: {draft.scale} %</Label>
              <input id="scale" type="range" min={50} max={100} step={5} value={draft.scale} className="accent-primary"
                onChange={(e) => setDraft({ ...draft, scale: Number(e.target.value) })} />
              <p className="text-muted-foreground text-xs">One scale for both: at 100 % the logo is 32 px high on the pages and 20 of the card's 44 px band.</p>
            </div>
            <div className="grid gap-2">
              <Label>On the card band</Label>
              <Select value={draft.card_style} onValueChange={(v) => setDraft({ ...draft, card_style: v as Branding["card_style"] })}>
                <SelectTrigger className="w-full"><SelectValue /></SelectTrigger>
                <SelectContent>
                  <SelectItem value="white">White, one colour (best on the coloured band)</SelectItem>
                  <SelectItem value="colour">The logo's own colours</SelectItem>
                </SelectContent>
              </Select>
            </div>
            <Button className="w-fit" disabled={!dirty || busy || !draft.company.trim()}
              onClick={() => void act(() => api.post("/api/settings/branding", { company: draft.company, scale: draft.scale, card_style: draft.card_style }))}>
              <Save /> Save
            </Button>
          </div>
        </Section>

        <Section title="Preview" description="How it looks now, with the settings above. Save to use them.">
          <div className="grid gap-5">
            <div>
              <p className="text-muted-foreground mb-2 text-xs">Menu on the web pages</p>
              <div className="bg-sidebar flex w-64 flex-col gap-1 rounded-md border p-3">
                <CompanyLogo branding={draft} className="object-contain object-left" />
                <span className="text-sm font-semibold">SISAL</span>
              </div>
            </div>
            <div>
              <p className="text-muted-foreground mb-2 text-xs">Card band, actual size</p>
              <div className="flex flex-wrap gap-3">
                {BANDS.map(([name, band]) => (
                  <div key={name} title={name} style={{ width: 204, height: 44, background: band, color: "#fff", padding: "0 12px", boxSizing: "border-box",
                    display: "flex", alignItems: "center", justifyContent: "space-between", fontFamily: "Barlow, Arial, sans-serif" }}>
                    <div style={{ display: "flex", flexDirection: "column", gap: 1 }}>
                      <BandLogo layout={{ logo: cardLogo, logo_scale: draft.scale, company: draft.company }} />
                      <div style={{ fontSize: 9, lineHeight: "12px", fontWeight: 600 }}>Site North</div>
                    </div>
                    <div style={{ fontFamily: "'Barlow Condensed', Arial, sans-serif", fontSize: 28, fontWeight: 700, letterSpacing: 1 }}>NTH</div>
                  </div>
                ))}
              </div>
            </div>
          </div>
        </Section>
      </div>
    </>
  )
}
