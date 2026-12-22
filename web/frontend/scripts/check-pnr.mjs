// Runs web/tests/personnummer_vectors.json against src/lib/personnummer.ts: npm run test:pnr
// (Node 22.18+ reads the TypeScript file directly; it has types only, no other TS features.)
import { readFileSync } from "node:fs"
import { parsePersonnummer } from "../src/lib/personnummer.ts"
const v = JSON.parse(readFileSync(new URL("../../tests/personnummer_vectors.json", import.meta.url), "utf8"))
const [y, m, d] = v.today.split("-").map(Number), today = new Date(y, m - 1, d)
let bad = 0
for (const x of v.valid) {
  const r = parsePersonnummer(x.in, today)
  const ok = r.ok && r.value.digits === x.digits && r.value.masked === x.masked && r.value.coordination === x.coordination && r.value.sex === x.sex
  if (!ok) { bad++; console.error("valid failed:", x, r) }
}
for (const x of v.invalid) {
  const r = parsePersonnummer(x.in, today)
  if (r.ok || !r.error.includes(x.why)) { bad++; console.error("invalid failed:", x, r) }
}
console.log(bad ? `${bad} failed` : `all ${v.valid.length + v.invalid.length} vectors pass`)
process.exit(bad ? 1 : 0)
