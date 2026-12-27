/** Takes the pictures of the admin site at a site (230 to 243), and tests the whole chain on the way: central, the program on the site
 *  server with a real PostgreSQL, the site's own pages, and the review in central afterwards.
 *
 *    PGHOST=127.0.0.1 PGUSER=postgres PYTHON=python3 node docs/take-site-admin-screenshots.mjs     (starts demo-site-admin.py by itself)
 *
 *  Needs playwright, see take-screenshots.mjs, and what demo-site-admin.py needs. */

import { spawn } from "node:child_process"
import { createInterface } from "node:readline"
import { browser, dialog, enrolAdmin, errors, open, shot, visitor } from "./screenshot-tools.mjs"

const demo = spawn(process.env.PYTHON ?? "python3", [new URL("./demo-site-admin.py", import.meta.url).pathname], { stdio: ["pipe", "pipe", "inherit"] })
const lines = createInterface({ input: demo.stdout })[Symbol.asyncIterator](), codes = {}
const next = async () => { const l = await lines.next(); if (l.done) throw new Error("The demo stopped"); return l.value }
/** One command to the demo. Returns its answer. */
async function tell(command) {
  demo.stdin.write(command + "\n")
  for (;;) { const l = await next(); if (!l.startsWith("In contact")) return l }
}
async function door(card, name, answer) {
  const got = await tell(`door ${card} ${name}`)
  if (got !== answer) throw new Error(`${card} at ${name}: ${got}, not ${answer}`)
}
for (let l = ""; !l.startsWith("READY");) { l = await next(); const m = l.match(/^CODE (\S+) (\S+)/); if (m) codes[m[1]] = m[2] }

/** Someone at the site, with the code from the server and a passkey of their own there. */
async function local(username, picture) {
  const page = await visitor("http://site.localhost:8100")
  await page.goto("/")
  await page.getByText("Use your enrolment code").click()
  await page.getByLabel("Username").fill(username)
  await page.getByLabel("Enrolment code").fill(codes[username])
  await page.getByRole("button", { name: "Continue" }).click()
  await page.getByRole("button", { name: "Register passkey" }).click()
  await page.getByRole("button", { name: "Sign in", exact: true }).click()
  if (picture) await shot(page, picture, { height: 720 })
  await page.getByRole("button", { name: "Sign in with passkey" }).click()
  await page.getByRole("button", { name: "Sign out" }).waitFor()
  return page
}
const button = (page, name) => page.getByRole("button", { name, exact: true })

await door("Omar", "B1 reception", "allow")
await door("Omar", "B1 turnstile", "allow")
await door("V-S01", "B1 reception", "card_not_valid")
const maja = await local("adm-maja", "230-site-sign-in"), karin = await local("adm-karin")
await maja.getByText("Connected", { exact: true }).waitFor()
await shot(maja, "231-site-online")
await open(maja, "/visitors", "Visitor cards")
await maja.getByText("Central SISAL can be reached").waitFor()

// Contact is lost
await tell("offline")
await maja.goto("/")
await maja.getByText("Offline", { exact: true }).waitFor()
await shot(maja, "232-site-offline")

// A card is stopped
await open(maja, "/staff", "Who may sign in")
await shot(maja, "233-site-staff", { height: 720 })
await open(maja, "/card", "Check a card")
const no = "7K4M-92QX"
await maja.getByLabel("Card number or code").fill(no)
await button(maja, "Look up").click()
await maja.getByRole("status").waitFor()
await shot(maja, "234-site-card")
await button(maja, "Stop card").click()
await dialog(maja).getByLabel("Reason").fill("Reported lost by phone")
await shot(maja, "235-site-stop-card")
await dialog(maja).getByRole("button", { name: "Stop card" }).click()
await maja.getByText("The card was stopped at this site").waitFor()
await open(maja, "/stops", "Stopped here")
await shot(maja, "236-site-stops", { height: 720 })

// A visitor
await open(maja, "/visitors", "Visitor cards")
await button(maja, "Hand out a card").click()
await dialog(maja).getByLabel("Visitor's name").fill("Eva Provsson")
await dialog(maja).getByLabel("Visits").fill("Lisa Berg")
await dialog(maja).getByRole("checkbox").check()
await shot(maja, "237-site-visitor-form")
await button(dialog(maja), "Send for approval").click()
await maja.getByText("Waits for approval").waitFor()
await door("V-S01", "B1 reception", "card_not_valid")
await open(karin, "/visitors", "Visitor cards")
await button(karin, "Approve").waitFor()
await shot(karin, "238-site-visitor-approve", { height: 720 })
await button(karin, "Approve").click()
await karin.getByText("Here", { exact: true }).waitFor()
await shot(karin, "239-site-visitor-here", { height: 720 })
await door("V-S01", "B1 reception", "allow")
await door("V-S01", "B1 turnstile", "no_right")
await open(maja, "/doors", "Door log")
await shot(maja, "240-site-door-log", { height: 720 })
await open(maja, "/log", "Staff log")
await shot(maja, "241-site-staff-log", { height: 900 })

// Contact is back, and central gets to know
await tell("online")
const start = Date.now()   // the program at the site notices within a few seconds, and the page shows what was true when it was opened
do { await karin.waitForTimeout(1000); await karin.reload(); await karin.getByText("Eva Provsson").waitFor() }
while (!(await karin.getByText("Central knows").isVisible()) && Date.now() - start < 15000)
await karin.getByText("Central knows").waitFor()
console.log(`Central knew about the visit after ${Math.round((Date.now() - start) / 1000)} s`)
await karin.waitForTimeout(500)
await button(karin, "End visit").click()
await button(karin, "Yes, I have it").click()
await karin.getByText("Ended", { exact: true }).waitFor()
await open(maja, "/", "Site South")
await button(maja, "Sync now").click()
await maja.waitForTimeout(4000)
const erik = await enrolAdmin("adm-erik", "E7RK2-ADM1N-S3T9P-2026Q")
await open(erik, "/admin/offline-visits", "Offline visits")
await erik.getByText("Eva Provsson").waitFor()
await shot(erik, "242-offline-visits")
await erik.getByRole("row", { name: /Eva Provsson/ }).getByRole("button", { name: "In order", exact: true }).click()
await erik.getByRole("row", { name: /Eva Provsson/ }).getByText("adm-erik").waitFor()
await open(erik, "/admin/site-status", "Site servers")
await erik.getByText("Reported lost by phone").waitFor()
await shot(erik, "243-stop-seen-in-central")
await karin.reload()
await karin.getByText("Name deleted here").waitFor()

demo.stdin.write("quit\n")
await browser.close()
if (errors.length) { console.error(errors); process.exit(1) }
process.exit(0)
