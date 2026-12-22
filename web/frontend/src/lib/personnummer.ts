/** Swedish personnummer and samordningsnummer: the same rules as sisal_web/personnummer.py, for quick feedback
 *  in forms. The server always has the final say. Both are tested against web/tests/personnummer_vectors.json.
 *  Rules: folkbokföringslagen 18 and 18 a §§, Skatteverket SKV 704 (check digit = Luhn over YYMMDDNNN). */

export type Personnummer = { digits: string; formatted: string; masked: string; coordination: boolean; sex: "male" | "female" }
export type PnrResult = { ok: true; value: Personnummer } | { ok: false; error: string }

const FORM = /^(\d{2})?(\d{2})(\d{2})(\d{2})([-+]?)(\d{3})(\d)$/

/** Is the check digit right? Takes the ten digits YYMMDDNNNC. */
export function luhnOk(ten: string): boolean {
  let total = 0
  for (let i = 0; i < ten.length; i++) {
    const n = Number(ten[i]) * (i % 2 === 0 ? 2 : 1)
    total += n > 9 ? n - 9 : n
  }
  return total % 10 === 0
}

const pad = (n: number, w = 2) => String(n).padStart(w, "0")

/** Check a number in any accepted form. today can be set in tests. */
export function parsePersonnummer(value: string, today: Date = new Date()): PnrResult {
  const s = (value ?? "").normalize("NFKC").trim().replace(/\s/g, "")
  const m = FORM.exec(s)
  if (!m) return { ok: false, error: "Write it as YYYYMMDD-NNNN (12 digits) or YYMMDD-NNNN" }
  const [, cc, yy, mm, dd, sep, nnn, c] = m
  if (cc && sep === "+") return { ok: false, error: "Use + only in the ten-digit form" }
  if (!luhnOk(yy + mm + dd + nnn + c)) return { ok: false, error: "The check digit does not match. Check for a typo" }
  let day = Number(dd)
  const coordination = day > 60
  if (coordination) day -= 60
  const month = Number(mm)
  const ty = today.getFullYear(), tm = today.getMonth() + 1, td = today.getDate()
  let year: number
  if (cc) year = Number(cc + yy)
  else {
    year = Math.floor(ty / 100) * 100 + Number(yy)
    if (year > ty || (year === ty && (month > tm || (month === tm && day > td)))) year -= 100
    if (sep === "+") year -= 100
  }
  const born = new Date(Date.UTC(year, month - 1, day))
  if (month < 1 || month > 12 || born.getUTCFullYear() !== year || born.getUTCMonth() !== month - 1 || born.getUTCDate() !== day)
    return { ok: false, error: "The birth date does not exist" + (coordination ? " (samordningsnummer: day minus 60)" : "") }
  if (born.getTime() > Date.UTC(ty, tm - 1, td)) return { ok: false, error: "The birth date is in the future" }
  if (year < ty - 130) return { ok: false, error: "The birth date is too far back" }
  const digits = `${pad(year, 4)}${pad(month)}${pad(day + (coordination ? 60 : 0))}${nnn}${c}`
  return { ok: true, value: {
    digits, formatted: `${digits.slice(0, 8)}-${digits.slice(8)}`, masked: `${digits.slice(0, 8)}-${digits[8]}**${digits[11]}`,
    coordination, sex: Number(nnn[2]) % 2 ? "male" : "female",
  } }
}

/** Search boxes: ten or more digits means the person typed a personnummer. */
export const looksLikePersonnummer = (s: string) => (s.match(/\d/g)?.length ?? 0) >= 10
