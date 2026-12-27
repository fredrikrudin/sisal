/** Takes the pictures of the guide that attaches a site server (200 to 207), and tests the whole flow with two admins on the way.
 *
 *    SISAL_SCHEME=http SISAL_PORT=8000 SISAL_SERVE_STATIC=frontend/dist uvicorn sisal_web.main:app --host 127.0.0.1 --port 8000
 *    node docs/take-site-server-screenshots.mjs     (a freshly started demo every time)
 *
 *  SISAL plays the server. With SISAL_SITE_CMD a real one is set up instead, and no pictures are saved: the command gets the path of
 *  the downloaded script as its last argument, and the code on its standard input. For example a script that copies the file to a
 *  virtual machine and runs `bash <file> --yes` there.
 *
 *  Needs playwright, see take-screenshots.mjs. The codes are the public demo codes from README.md. */

import { spawn } from "node:child_process"
import { createHash } from "node:crypto"
import { readFileSync } from "node:fs"
import { createRequire } from "node:module"

const { chromium } = createRequire(import.meta.url)("playwright")
const ADMIN = "http://admin.localhost:8000", OUT = new URL("./screenshots/", import.meta.url).pathname, REAL = process.env.SISAL_SITE_CMD
const browser = await chromium.launch()
const errors = []

/** A signed-in admin in a browser of their own, with a software passkey. */
async function admin(username, code) {
  const context = await browser.newContext({ viewport: { width: 1360, height: 900 }, deviceScaleFactor: 2, reducedMotion: "reduce", baseURL: ADMIN, timezoneId: "Europe/Stockholm", acceptDownloads: true })
  context.setDefaultTimeout(8000)
  const page = await context.newPage()
  page.on("pageerror", (e) => errors.push(String(e)))
  const cdp = await context.newCDPSession(page)
  await cdp.send("WebAuthn.enable")
  await cdp.send("WebAuthn.addVirtualAuthenticator", { options: {
    protocol: "ctap2", transport: "internal", hasResidentKey: true, hasUserVerification: true, isUserVerified: true, automaticPresenceSimulation: true } })
  await page.goto("/")
  await page.getByText("Use your enrolment code").click()
  await page.getByLabel("Username").fill(username)
  await page.getByLabel("Enrolment code").fill(code)
  await page.getByRole("button", { name: "Continue" }).click()
  await page.getByRole("button", { name: "Register passkey" }).click()
  await page.getByRole("button", { name: "Sign in", exact: true }).click()
  await page.getByRole("button", { name: "Sign in with passkey" }).click()
  await page.getByRole("button", { name: "Jag har läst informationen" }).click()
  await page.getByRole("button", { name: "Sign out" }).waitFor()
  const later = page.getByRole("button", { name: "Not now" })          // the question about the emergency account
  if (await later.isVisible()) await later.click()
  await later.waitFor({ state: "detached" })
  return page
}

/** A picture that is as high as the page. */
async function shot(page, name) {
  if (REAL) return
  await page.setViewportSize({ width: 1360, height: 900 })
  await page.waitForTimeout(350)
  const height = await page.evaluate(() => Math.max(560, ...[...document.querySelectorAll("main *")].map((e) => e.getBoundingClientRect().bottom + 40)))
  await page.setViewportSize({ width: 1360, height: Math.ceil(height) })
  await page.waitForTimeout(200)
  await page.screenshot({ path: `${OUT}${name}.png` })
  console.log(name)
}

/** Run the script on a real server. Resolves with the number once it is shown; done is the exit code. */
function realServer(file, code) {
  const [cmd, ...args] = REAL.split(" ")
  const p = spawn(cmd, [...args, file], { stdio: ["pipe", "pipe", "inherit"] })
  p.stdin.end(code + "\n")
  let text = ""
  const done = new Promise((r) => p.on("exit", r))
  const number = new Promise((ok, no) => {
    p.stdout.on("data", (d) => { process.stdout.write(d); text += d; const m = text.match(/number of this server:\s+(\S+)/); if (m) ok(m[1]) })
    done.then((c) => no(new Error(`The script stopped with ${c}`)))
  })
  return { number, done }
}

const button = (page, name) => page.getByRole("button", { name, exact: true })
const erik = await admin("adm-erik", "E7RK2-ADM1N-S3T9P-2026Q")
const karin = await admin("adm-karin", "K4R1N-ADM1N-B7K2P-2026Q")

// Which site, and its server's name
await erik.goto("/settings/sites")
await erik.getByRole("link", { name: "Attach a server" }).click()
await erik.locator("form").getByRole("combobox").click()
await erik.getByRole("option", { name: "Site East" }).click()
await erik.getByLabel("Name of the server").fill("east-1")
await shot(erik, "200-attach-choose")
await button(erik, "Next").click()

// The script and the code
await erik.getByText("Waiting for the server to call").waitFor()
const [file] = await Promise.all([erik.waitForEvent("download"), erik.getByRole("link", { name: "sisal-site-east-1.sh" }).click()])
const path = `/tmp/${file.suggestedFilename()}`
await file.saveAs(path)
const sum = createHash("sha256").update(readFileSync(path)).digest("hex")
await erik.getByText(sum).waitFor()
const code = (await erik.locator("code[aria-labelledby=code]").innerText()).trim()
await shot(erik, "201-attach-script")

// The server calls, and the checks pass
let number, server
if (REAL) {
  server = realServer(path, code)
  number = await server.number
  await erik.getByText("Is it the right server?").waitFor()
} else {
  await button(erik, "Pretend to be the server").click()
  number = (await erik.locator("#pretend-screen").innerText()).match(/number of this server:\s+(\S+)/)[1]
}
await erik.getByLabel("The number of the server").fill("AAAA-BBBB-CCCC-DDDD")
await button(erik, "Next").click()
await erik.getByText("That is not the number").waitFor()
await shot(erik, "203-attach-wrong-number")
await erik.reload()
if (!REAL) await erik.getByText("Is it the right server?").waitFor()
await shot(erik, "202-attach-checks")
await erik.getByLabel("The number of the server").fill(number.toLowerCase())
await button(erik, "Next").click()
await erik.getByText("Waiting for another admin").waitFor()

// The other admin finds it and approves
await karin.goto("/settings/sites")
await karin.getByText("Servers on their way in").waitFor()
await shot(karin, "204-attach-waiting")
await karin.getByRole("link", { name: "Open" }).click()
await button(karin, "Approve").waitFor()
await shot(karin, "205-attach-approve")
await button(karin, "Approve").click()

// The first sync
await erik.getByText("Site East is attached").waitFor({ timeout: 30000 })
await shot(erik, "206-attached")
if (server && await server.done) throw new Error("The script failed at the end")
await erik.goto("/settings/sites")
await erik.getByText("east-1").waitFor()
await shot(erik, "207-sites")

await browser.close()
if (errors.length) { console.error(errors); process.exit(1) }
