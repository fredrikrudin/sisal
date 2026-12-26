/** Takes the pictures of the backup page (154 to 160), and tests the whole flow with two admins on the way.
 *
 *    mkdir -m 700 /tmp/sisal-backup
 *    SISAL_BACKUP_DIR=/tmp/sisal-backup SISAL_SCHEME=http SISAL_PORT=8000 SISAL_SERVE_STATIC=frontend/dist \
 *      uvicorn sisal_web.main:app --host 127.0.0.1 --port 8000
 *    node docs/take-backup-screenshots.mjs     (a freshly started demo and an empty folder every time)
 *
 *  Needs playwright, see take-screenshots.mjs. The codes are the public demo codes from README.md. The recovery key in picture 154
 *  belongs to a demo that no longer exists. */

import { createRequire } from "node:module"

const { chromium } = createRequire(import.meta.url)("playwright")
const ADMIN = "http://admin.localhost:8000", OUT = new URL("./screenshots/", import.meta.url).pathname
const browser = await chromium.launch()
const errors = []

/** A signed-in admin in a browser of their own, with a software passkey. */
async function admin(username, code) {
  const context = await browser.newContext({ viewport: { width: 1360, height: 900 }, deviceScaleFactor: 2, reducedMotion: "reduce", baseURL: ADMIN, timezoneId: "Europe/Stockholm" })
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

async function shot(page, name, { height = 900, target } = {}) {
  await page.setViewportSize({ width: 1360, height })
  await page.waitForLoadState("networkidle")
  await page.waitForTimeout(350)
  await (target ?? page).screenshot({ path: `${OUT}${name}.png` })
  console.log(name)
}

const backup = async (page) => { await page.goto("/settings/backup"); await page.getByRole("heading", { name: "Backup", level: 1 }).waitFor() }
const button = (page, name) => page.getByRole("button", { name, exact: true })
const dialog = (page) => page.getByRole("dialog").last()

const erik = await admin("adm-erik", "E7RK2-ADM1N-S3T9P-2026Q")
const karin = await admin("adm-karin", "K4R1N-ADM1N-B7K2P-2026Q")

// The recovery key: made by one, approved by the other
await backup(erik)
await button(erik, "Make a recovery key").click()
const key = (await erik.locator("#recovery-key .font-mono").innerText()).trim()
await shot(erik, "154-recovery-key", { target: dialog(erik) })
await button(erik, "I have saved it").click()
await dialog(erik).getByLabel("Recovery key").fill(key.toLowerCase())
await button(erik, "Confirm").click()
await erik.getByText("waits for another admin").waitFor()
await backup(karin)
await karin.getByText("Ask adm-erik").waitFor()
await shot(karin, "155-approve-recovery-key", { height: 620 })
await button(karin, "Approve").click()
await karin.getByText("approved by adm-karin").waitFor()

// Backups by hand of both kinds, and the page
await backup(erik)
for (const n of [0, 1]) {
  await button(erik, "Back up now").nth(n).click()
  await erik.getByText("The backup is made and checked.").nth(0).waitFor()
  await erik.getByText("Working").nth(n).waitFor()
}
await backup(erik)
await shot(erik, "156-backup", { height: 1240 })
const row = (page, text) => page.getByRole("row", { name: new RegExp(text) }).first()

// Test one, and ask for a restore
await row(erik, "Full backup").getByRole("button", { name: "Test" }).click()
await dialog(erik).getByLabel(/Recovery key/).fill(key)
await dialog(erik).getByRole("button", { name: "Test" }).click()
await dialog(erik).getByText("the backup is whole").waitFor()
await shot(erik, "157-test-backup", { target: dialog(erik) })
await dialog(erik).getByRole("button", { name: "Close" }).first().click()
await row(erik, "Full backup").getByRole("button", { name: "Restore" }).click()
await dialog(erik).getByLabel("Reason").fill("Access rights at Site North were removed by mistake this morning")
await shot(erik, "158-ask-for-restore", { target: dialog(erik) })
await dialog(erik).getByRole("button", { name: "Ask" }).click()
await erik.getByText("Another admin must carry it out.").waitFor()

// The other admin carries it out
await backup(karin)
await button(karin, "Carry out").click()
await dialog(karin).getByLabel(/Recovery key/).fill(key)
await button(karin, "Next").click()
await dialog(karin).getByText("A full backup is made first").waitFor()
await shot(karin, "159-restore", { target: dialog(karin) })
await button(karin, "Restore").last().click()
await dialog(karin).getByText("The backup is restored").waitFor()
await shot(karin, "160-restored", { target: dialog(karin) })
await button(karin, "Sign in again").click()
await button(karin, "Sign in with passkey").click()
await button(karin, "Sign out").waitFor()
await backup(karin)
await karin.getByText("Before a restore").waitFor()
await erik.goto("/settings/backup")
await button(erik, "Sign in with passkey").waitFor()                // signed out by the restore

await browser.close()
if (errors.length) { console.error(errors); process.exit(1) }
