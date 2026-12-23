// Tests src/lib/scanner.ts: reading codes, and explaining a wrongly set scanner. Run: npm run test:scanner
// (Node 22.18+ reads the TypeScript file directly; it has types only, no other TS features.)
import assert from "node:assert/strict"
import { diagnose, isPassportPart, readCode, readLicence, readPassport } from "../src/lib/scanner.ts"

const ref = "1B19D8CF02F004561AEA4A43", url = `https://sisal.example.com/scan/${ref}`
// The same keys pressed on a US layout, read by a computer with a Swedish one
const swedish = (t) => [...t].map((c) => ({ ":": "Ö", "/": "-", "-": "+", "_": "?", "?": "_", "&": "/" })[c] ?? c).join("")
const german = (t) => [...swedish(t)].map((c) => ({ z: "y", y: "z", Z: "Y", Y: "Z" })[c] ?? c).join("")
const swap = (t) => [...t].map((c) => (c === c.toLowerCase() ? c.toUpperCase() : c.toLowerCase())).join("")

for (const t of [url, ` ${url} `, ref, swedish(url), german(url), swap(url), `https://admin.localhost:8000/admin/scan/${ref}`])
  assert.deepEqual(readCode(t), { kind: "card", ref }, t)
for (const t of ["7G4K-M9QX", "7G4K+M9QX", "7g4k-m9qx"]) assert.deepEqual(readCode(t), { kind: "ticket", ref: "7G4K-M9QX" }, t)
for (const t of ["", "Anna Lindqvist", "19850412-2386", "7K4M92QX", "3HV8-PT6WX", "https://example.com/", `${url}00`, url.slice(0, -1), `x${ref}`, "1000-2000"])
  assert.equal(readCode(t), null, t)

assert.equal(readLicence("8504122386"), "8504122386")
assert.equal(readLicence("198504122386"), "198504122386")
for (const t of ["850412238", "850412-2386", ref, "", "85041223861"]) assert.equal(readLicence(t), null, t)

// The specimen passport from PRADO, the EU register of ID documents: SWE-AP-03002
const one = "P<SWESPECIMEN<<SVEN".padEnd(44, "<"), two = "59000005<7SWE8703145M1208021198703142391<<48"
const semicolons = (t) => t.replaceAll("<", ";")             // US scanner, Swedish computer
for (const t of [one + two, semicolons(one + two), (one + two).toLowerCase(), ` ${one}${two}\n`]) assert.equal(readPassport(t), one + two, t)
for (const t of [one, two, two + one, `${one}${two}<`, one + two.slice(1), url, "", "P".repeat(88)]) assert.equal(readPassport(t), null, t)
for (const t of [one, two, two + one, one + two.slice(1), semicolons(two)]) assert.ok(isPassportPart(t), t)
for (const t of [url, swedish(url), ref, "", "Please compare the photo with the person at the desk", `https://example.com/${"a".repeat(40)}`]) assert.ok(!isPassportPart(t), t)

const code = "SISAL-TEST:https://sisal.test/0123456789/azqwyAZQWY_?&"
const check = (text, level, title, more = {}) => {
  const d = diagnose(code, { text, end: "Enter", keypad: false, ...more })
  assert.equal(d.level, level, text)
  assert.match(d.title, title)
}
check(code, "pass", /correctly/)
check(code, "works", /does not press Enter/, { end: "none" })
check(code, "works", /Tab/, { end: "Tab" })
check(swap(code), "works", /swapped/)
check(swedish(code), "works", /different keyboard layouts/)
check(german(code), "fail", /arrive wrong/)
check(`]Q1${code}`, "fail", /extra characters/)
check(code.slice(0, 20), "fail", /Only a part/)
check(url, "fail", /another code/)
check(one.replace("SPECIMEN", "TESTER") + two, "fail", /another code/)
check("", "fail", /keypad/, { keypad: true })
console.log("scanner: all cases pass")
