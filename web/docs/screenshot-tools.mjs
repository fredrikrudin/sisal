/** What take-screenshots.mjs, take-quick-login-screenshots.mjs and take-emergency-screenshots.mjs share: browsers with a software passkey, sign-in, and pictures. */

import { createHmac } from "node:crypto"
import { mkdirSync } from "node:fs"
import { createRequire } from "node:module"

const { chromium } = createRequire(import.meta.url)("playwright")
export const PUBLIC = "http://localhost:8000", ADMIN = "http://admin.localhost:8000"
export const OUT = new URL("./screenshots/", import.meta.url).pathname
mkdirSync(OUT, { recursive: true })

export const browser = await chromium.launch()
export const errors = []
const TIMEOUT = 8000

/** A signed-out browser of its own, with a software passkey unless passkey is false. */
export async function visitor(origin, passkey = true) {
  const context = await browser.newContext({ viewport: { width: 1360, height: 900 }, deviceScaleFactor: 2, reducedMotion: "reduce", baseURL: origin })
  context.setDefaultTimeout(TIMEOUT)
  const page = await context.newPage()
  page.on("pageerror", (e) => errors.push(String(e)))
  if (!passkey) return page
  const cdp = await context.newCDPSession(page)
  await cdp.send("WebAuthn.enable")
  await cdp.send("WebAuthn.addVirtualAuthenticator", { options: {
    protocol: "ctap2", transport: "internal", hasResidentKey: true, hasUserVerification: true, isUserVerified: true, automaticPresenceSimulation: true } })
  return page
}

/** Waits until the page has its data, then saves the picture. height makes room for a long page or dialog. */
export async function shot(page, name, { height = 900, target } = {}) {
  await page.setViewportSize({ width: 1360, height })
  await page.waitForLoadState("networkidle")
  await page.waitForTimeout(350)
  await (target ?? page).screenshot({ path: `${OUT}${name}.png` })
  console.log(name)
}

export async function open(page, path, heading) {
  await page.goto(path)
  await page.getByRole("heading", { name: heading, level: 1 }).waitFor()
}

/** Today's code from an authenticator app (RFC 6238). */
export function totp(secret) {
  const bits = [...secret].map((c) => "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567".indexOf(c).toString(2).padStart(5, "0")).join("")
  const key = Buffer.from(bits.match(/.{8}/g).map((b) => parseInt(b, 2)))
  const step = Buffer.alloc(8)
  step.writeBigUInt64BE(BigInt(Math.floor(Date.now() / 30000)))
  const h = createHmac("sha1", key).update(step).digest(), o = h[19] & 15
  return String((h.readUInt32BE(o) & 0x7fffffff) % 1e6).padStart(6, "0")
}

/** An admin of every site is asked once whether to set up the emergency account. Answers "not now". */
export async function notNow(page) {
  const button = page.getByRole("button", { name: "Not now" })
  if (await button.isVisible()) await button.click()
  await button.waitFor({ state: "detached" })
}

/** The first sign-in shows the information about logging and personal data. Confirms it and goes on to the menu. With askEmergency
 *  it stops at the question about the emergency account, if there is one. */
export async function readNotice(page, picture, askEmergency) {
  const read = page.getByRole("button", { name: "Jag har läst informationen" })
  await read.waitFor()
  if (picture) await shot(page, picture)
  await read.click()
  await page.getByRole("button", { name: "Sign out" }).waitFor()
  if (!askEmergency) await notNow(page)
}

export async function signIn(username, password, secret, noticePicture) {
  const page = await visitor(PUBLIC)
  await page.goto("/")
  await page.getByLabel("Username").fill(username)
  await page.getByLabel("Password").fill(password)
  await page.getByRole("button", { name: "Continue" }).click()
  await page.getByText("Code from your authenticator app").waitFor()
  await page.keyboard.type(totp(secret))
  await readNotice(page, noticePicture)
  return page
}

export async function enrolAdmin(username, code, pictures, askEmergency) {
  const page = await visitor(ADMIN)
  await page.goto("/")
  await page.getByText("Use your enrolment code").click()
  await page.getByLabel("Username").fill(username)
  await page.getByLabel("Enrolment code").fill(code)
  if (pictures) await shot(page, "40-enrol-code", { height: 720 })
  await page.getByRole("button", { name: "Continue" }).click()
  await page.getByRole("button", { name: "Register passkey" }).waitFor()
  if (pictures) await shot(page, "41-enrol-admin", { height: 720 })
  await page.getByRole("button", { name: "Register passkey" }).click()
  await page.getByRole("button", { name: "Sign in", exact: true }).click()
  await page.getByRole("button", { name: "Sign in with passkey" }).click()
  await readNotice(page, undefined, askEmergency)
  return page
}

export const dialog = (page) => page.getByRole("dialog").last()

/** Opens the panel of a person from the list under People. */
export async function person(page, name) {
  await open(page, "/admin/people", "People")
  await page.getByRole("row", { name: new RegExp(name) }).click()
  await dialog(page).getByText(name).first().waitFor()
}

/** Chooses from a drop-down inside the open dialog. */
export async function pick(page, label, option) {
  await dialog(page).locator("div.grid", { has: page.locator(`label:text-is("${label}")`) }).last().getByRole("combobox").click()
  await page.getByRole("option", { name: option }).first().click()
}

/** Says yes to both consents on the consent page or in the consent dialog, and waits until the answer is saved. */
export async function giveConsent(page) {
  await page.getByRole("checkbox").first().check()
  await page.getByRole("checkbox").nth(1).check()
  await page.getByRole("button", { name: "Jag samtycker", exact: true }).click()
  await page.getByText("Ditt svar är sparat").waitFor()
}
