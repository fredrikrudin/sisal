// Writes one text file with the license texts of every installed production package.
//   node scripts/collect-licenses.mjs <output file>
// Reads package-lock.json, so indirect packages are included. Stops if a package names no license.
import { existsSync, readdirSync, readFileSync, writeFileSync } from "node:fs"
import path from "node:path"

const out = process.argv[2]
if (!out) throw new Error("usage: collect-licenses.mjs <output file>")

const lock = JSON.parse(readFileSync("package-lock.json", "utf8"))
const sections = []
const withoutText = []

for (const [dir, info] of Object.entries(lock.packages)) {
  if (!dir || info.dev || info.devOptional || !existsSync(dir)) continue // root, build tools, other platforms
  const pkg = JSON.parse(readFileSync(path.join(dir, "package.json"), "utf8"))
  const license = pkg.license ?? info.license
  if (!license) throw new Error(`${pkg.name} names no license`)
  const files = readdirSync(dir).filter((f) => /^(licen[cs]e|copying|notice|ofl)/i.test(f)).sort()
  const texts = files.map((f) => readFileSync(path.join(dir, f), "utf8").trim())
  if (!texts.length) withoutText.push(`${pkg.name}@${pkg.version} (${license})`)
  const author = typeof pkg.author === "string" ? pkg.author : pkg.author?.name
  sections.push([
    "=".repeat(78),
    `${pkg.name} ${pkg.version}`,
    `License: ${license}`,
    ...(author ? [`Author: ${author}`] : []),
    "",
    texts.join("\n\n") || "The package includes no license file. The license above is the one it declares.",
    "",
  ].join("\n"))
}

if (!sections.length) throw new Error("no packages found: run npm ci first")
writeFileSync(out, sections.join("\n"))
console.log(`${sections.length} packages written to ${out}`)
if (withoutText.length) console.log(`No license file in: ${withoutText.join(", ")}`)
