/** What everyone reads before their first page: logging (NIS2), personal data (GDPR) and security vetting. Shown again when
 *  the text changes. It can always be read again under What I have agreed to. */

import { useState } from "react"
import { Button } from "@/components/ui/button"
import { Card, CardContent } from "@/components/ui/card"
import { api } from "@/lib/api"
import { useAuth } from "@/lib/auth"
import { useApi } from "@/lib/use-api"
import { ErrorNote, Loading } from "@/shared/bits"

type Lang = "sv" | "en"
export type NoticeText = { title: string; sections: { heading: string; body: string[] }[]; agree: string }
type Notice = { version: string; due: boolean; read_at: string | null; text: Record<Lang, NoticeText> }

/** Swedish or English. */
export function LangButtons({ lang, onChange }: { lang: Lang; onChange: (l: Lang) => void }) {
  return (
    <div className="flex gap-1" role="group" aria-label="Språk / Language">
      {(["sv", "en"] as const).map((l) => <Button key={l} size="sm" variant={l === lang ? "default" : "outline"} aria-pressed={l === lang} onClick={() => onChange(l)}>{l === "sv" ? "Svenska" : "English"}</Button>)}
    </div>
  )
}

/** The headings and paragraphs, here and under What I have agreed to. */
export function NoticeBody({ text }: { text: NoticeText }) {
  return <>{text.sections.map((x) => (
    <section key={x.heading} className="grid gap-1.5">
      <h2 className="text-sm font-semibold">{x.heading}</h2>
      {x.body.map((p, i) => <p key={i} className="text-sm leading-relaxed">{p}</p>)}
    </section>
  ))}</>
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
        <NoticeBody text={t} />
        <ErrorNote message={err} />
        <div className="flex flex-wrap gap-2">
          <Button onClick={() => void confirm()}>{t.agree}</Button>
          <Button variant="ghost" onClick={() => void logout()}>{lang === "sv" ? "Logga ut" : "Sign out"}</Button>
        </div>
      </CardContent></Card>
    </main>
  )
}
