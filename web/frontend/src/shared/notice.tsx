/** The notice that use of SISAL is logged (NIS2). Shown once after sign-in, and again when the text or the time changes.
 *  It can always be read again under Sign-in and security. */

import { useState } from "react"
import { Button } from "@/components/ui/button"
import { Card, CardContent } from "@/components/ui/card"
import { api } from "@/lib/api"
import { useAuth } from "@/lib/auth"
import { fmtTime, useApi } from "@/lib/use-api"
import { ErrorNote, Loading, Section } from "@/shared/bits"

type Lang = "sv" | "en"
type Notice = { version: string; due: boolean; read_at: string | null; text: Record<Lang, { title: string; body: string[]; agree: string }> }

function LangButtons({ lang, onChange }: { lang: Lang; onChange: (l: Lang) => void }) {
  return (
    <div className="flex gap-1" role="group" aria-label="Språk / Language">
      {(["sv", "en"] as const).map((l) => <Button key={l} size="sm" variant={l === lang ? "default" : "outline"} aria-pressed={l === lang} onClick={() => onChange(l)}>{l === "sv" ? "Svenska" : "English"}</Button>)}
    </div>
  )
}

/** The whole page, before the first page after sign-in. */
export function NoticePage() {
  const { refresh, logout } = useAuth()
  const { data, error, reload } = useApi<Notice>("/api/auth/notice")
  const [lang, setLang] = useState<Lang>("sv")
  const [err, setErr] = useState<string | null>(null)
  if (!data) return error ? <ErrorNote message={error} /> : <Loading />
  const t = data.text[lang]
  async function confirm() {
    try { await api.post("/api/auth/notice", { version: data!.version, lang }); await refresh() } catch (e) { setErr((e as Error).message); await reload() }
  }
  return (
    <main className="bg-muted/40 flex min-h-svh items-center justify-center p-5" lang={lang}>
      <Card className="w-full max-w-xl"><CardContent className="grid gap-4">
        <LangButtons lang={lang} onChange={setLang} />
        <h1 className="text-xl font-semibold">{t.title}</h1>
        {t.body.map((p, i) => <p key={i} className="text-sm leading-relaxed">{p}</p>)}
        <ErrorNote message={err} />
        <div className="flex flex-wrap gap-2">
          <Button onClick={() => void confirm()}>{t.agree}</Button>
          <Button variant="ghost" onClick={() => void logout()}>{lang === "sv" ? "Logga ut" : "Sign out"}</Button>
        </div>
      </CardContent></Card>
    </main>
  )
}

/** The same text under Sign-in and security, with the date it was confirmed. */
export function NoticeSection() {
  const { data } = useApi<Notice>("/api/auth/notice")
  const [lang, setLang] = useState<Lang>("sv")
  if (!data) return null
  const t = data.text[lang]
  return (
    <Section title="What is logged" description={data.read_at ? `You confirmed this ${fmtTime(data.read_at)}.` : undefined}>
      <div className="grid gap-3" lang={lang}>
        <LangButtons lang={lang} onChange={setLang} />
        {t.body.map((p, i) => <p key={i} className="text-sm leading-relaxed">{p}</p>)}
      </div>
    </Section>
  )
}
