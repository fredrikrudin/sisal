/** Takes the screenshots that the READMEs show, from a freshly started demo.
 *
 *    npm install --no-save playwright          (once, if you don't have it)
 *    SISAL_SCHEME=http SISAL_PORT=8000 SISAL_SERVE_STATIC=frontend/dist \
 *      uvicorn sisal_web.main:app --host 127.0.0.1 --port 8000
 *    node docs/take-screenshots.mjs            (restart the demo before every run: it uses the one-time codes)
 *
 *  Run it again after a change that is visible in the menus or on these pages. It overwrites pictures in
 *  docs/screenshots/. The cards, the scan pages, the logo, the guest and consent pages (90, 92 to 100), the vehicle symbols (139), the security log (107 to 109),
 *  the scanner pages (110 to 117, 125 to 127), the camera pages (118 to 122, with a drawn face as the camera) and the consent mail (124) are not
 *  included; they were taken by hand.
 *  The passwords and codes are the public demo logins from README.md. Never point this at a real installation. */

import { createHmac } from "node:crypto"
import { mkdirSync } from "node:fs"
import { createRequire } from "node:module"

const { chromium } = createRequire(import.meta.url)("playwright")
const PUBLIC = "http://localhost:8000", ADMIN = "http://admin.localhost:8000"
const OUT = new URL("./screenshots/", import.meta.url).pathname
mkdirSync(OUT, { recursive: true })

const browser = await chromium.launch()
const errors = []
const TIMEOUT = 8000

/** A signed-out browser of its own, with a software passkey. */
async function visitor(origin) {
  const context = await browser.newContext({ viewport: { width: 1360, height: 900 }, deviceScaleFactor: 2, reducedMotion: "reduce", baseURL: origin })
  context.setDefaultTimeout(TIMEOUT)
  const page = await context.newPage()
  page.on("pageerror", (e) => errors.push(String(e)))
  const cdp = await context.newCDPSession(page)
  await cdp.send("WebAuthn.enable")
  await cdp.send("WebAuthn.addVirtualAuthenticator", { options: {
    protocol: "ctap2", transport: "internal", hasResidentKey: true, hasUserVerification: true, isUserVerified: true, automaticPresenceSimulation: true } })
  return page
}

/** Waits until the page has its data, then saves the picture. height makes room for a long page or dialog. */
async function shot(page, name, { height = 900, target } = {}) {
  await page.setViewportSize({ width: 1360, height })
  await page.waitForLoadState("networkidle")
  await page.waitForTimeout(350)
  await (target ?? page).screenshot({ path: `${OUT}${name}.png` })
  console.log(name)
}

async function open(page, path, heading) {
  await page.goto(path)
  await page.getByRole("heading", { name: heading, level: 1 }).waitFor()
}

/** Today's code from an authenticator app (RFC 6238). */
function totp(secret) {
  const bits = [...secret].map((c) => "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567".indexOf(c).toString(2).padStart(5, "0")).join("")
  const key = Buffer.from(bits.match(/.{8}/g).map((b) => parseInt(b, 2)))
  const step = Buffer.alloc(8)
  step.writeBigUInt64BE(BigInt(Math.floor(Date.now() / 30000)))
  const h = createHmac("sha1", key).update(step).digest(), o = h[19] & 15
  return String((h.readUInt32BE(o) & 0x7fffffff) % 1e6).padStart(6, "0")
}

/** The first sign-in shows the information about logging and personal data. Confirms it and goes on to the menu. */
async function readNotice(page, picture) {
  const read = page.getByRole("button", { name: "Jag har läst informationen" })
  await read.waitFor()
  if (picture) await shot(page, picture)
  await read.click()
  await page.getByRole("button", { name: "Sign out" }).waitFor()
}

async function signIn(username, password, secret, noticePicture) {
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

async function enrolAdmin(username, code, pictures) {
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
  await readNotice(page)
  return page
}

const dialog = (page) => page.getByRole("dialog").last()

/** Opens the panel of a person from the list under People. */
async function person(page, name) {
  await open(page, "/admin/people", "People")
  await page.getByRole("row", { name: new RegExp(name) }).click()
  await dialog(page).getByText(name).first().waitFor()
}

/** Chooses from a drop-down inside the open dialog. */
async function pick(page, label, option) {
  await dialog(page).locator("div.grid", { has: page.locator(`label:text-is("${label}")`) }).last().getByRole("combobox").click()
  await page.getByRole("option", { name: option }).first().click()
}

/** Says yes to both consents on the consent page or in the consent dialog, and waits until the answer is saved. */
async function giveConsent(page) {
  await page.getByRole("checkbox").first().check()
  await page.getByRole("checkbox").nth(1).check()
  await page.getByRole("button", { name: "Jag samtycker", exact: true }).click()
  await page.getByText("Ditt svar är sparat").waitFor()
}

// Public site: sign-in, a card holder and a partner company
const front = await visitor(PUBLIC)
await front.goto("/")
await front.getByLabel("Username").waitFor()
await shot(front, "01-login-public", { height: 760 })

const anna = await signIn("anna", "demo-anna-2026", "A5ISCDH3YEBPJ7XSJB5OH6Q57RVGF3B6", "103-first-sign-in")
await shot(anna, "02-user-home")
await open(anna, "/user/access", "Access")
await shot(anna, "04-user-access")
await open(anna, "/user/cards", "Cards")
await anna.getByRole("button", { name: "Preview" }).first().click()
await shot(anna, "24-user-card-preview")

// The same card holder: consent, what they have agreed to, and their account
await open(anna, "/user/cards", "Cards")
await anna.getByRole("button", { name: "Read and answer" }).first().click()
await anna.getByRole("checkbox").first().waitFor()
await shot(anna, "102-consent-my-sisal")
await giveConsent(anna)
await open(anna, "/user/agreements", /./)
await anna.getByText("Consent given").first().waitFor()
await shot(anna, "106-agreed-to")
await open(anna, "/user/about", /./)
await shot(anna, "104-about")
await open(anna, "/user/account", "My account")
await shot(anna, "105-my-account")

const partner = await signIn("partner", "demo-partner-2026", "2WDQRKUVREXN74TGXMPPHTDST7VT2KPN")
await shot(partner, "06-customer-home", { height: 760 })
await open(partner, "/customer/staff", "Staff")
await shot(partner, "07-customer-staff", { height: 760 })
await open(partner, "/customer/agreement", "Data and security")        // one yes for the whole company
for (const k of [0, 1, 2]) await partner.getByRole("checkbox").nth(k).check()
await partner.getByLabel("Företrädarens namn").fill("Karin Berg")
await partner.getByLabel("Titel").fill("VD")
await shot(partner, "140-organisation-agreement", { height: 1320 })
await partner.getByRole("button", { name: "Godkänn avtalet" }).click()
await partner.getByRole("button", { name: "End the agreement" }).waitFor()
await shot(partner, "141-organisation-agreement-accepted", { height: 1000 })

// Several users in one browser: Anna locks her session, the partner signs in, and Anna comes back with her own second factor
await open(anna, "/user/account", "My account")
await anna.getByRole("button", { name: "Add passkey" }).click()
await dialog(anna).getByLabel("Name").fill("Phone")
await dialog(anna).getByRole("button", { name: "Continue" }).click()
await anna.getByRole("cell", { name: "Phone", exact: true }).waitFor()
await anna.getByRole("button", { name: "Switch user" }).click()
await anna.getByRole("button", { name: "Sign in as somebody else" }).click()
await anna.getByLabel("Username").fill("partner")
await anna.getByLabel("Password").fill("demo-partner-2026")
await anna.getByRole("button", { name: "Continue" }).click()
await anna.getByText("Code from your authenticator app").waitFor()
await anna.waitForTimeout(31000)                                // a code works once, and the partner has just used one
await anna.keyboard.type(totp("2WDQRKUVREXN74TGXMPPHTDST7VT2KPN"))
await anna.getByLabel("1 more signed in").waitFor()
await shot(anna, "148-more-signed-in", { height: 420 })
await anna.getByRole("button", { name: "Switch user" }).click()
await anna.getByRole("button", { name: "Sign out everyone" }).waitFor()
await shot(anna, "146-switch-user", { height: 720 })
await anna.getByRole("button", { name: /Anna Lindqvist/ }).click()
await shot(anna, "147-switch-user-confirm", { height: 760 })
await anna.getByRole("button", { name: "Use your passkey" }).click()
await anna.getByRole("heading", { name: /Anna/, level: 1 }).waitFor()

// Admin site: an admin with the setup right
const erik = await enrolAdmin("adm-erik", "E7RK2-ADM1N-S3T9P-2026Q", true)
for (const [path, heading, name, height] of [
  ["/admin", "Overview", "11-admin-dashboard", 1000],
  ["/admin/approvals", "Approvals", "13-admin-approvals", 1000],
  ["/admin/cards", "Card printing", "20-card-queue", 1000],
  ["/admin/secdash", "Security dashboard", "84-secdash-admin", 1150],
  ["/settings/places", "Places and zones", "14-settings-places", 1000],
  ["/settings/cards", "Cards and sign-in", "56-verify-clients", 1000],
  ["/settings/directories", "Directories", "80-directories-settings", 1000],
  ["/settings/permits", /./, "91-permit-levels", 1000],
  ["/settings/admins", "Admin rights", "16-settings-admins", 1000],
  ["/settings/database", "Database", "87-database", 1100],
  ["/settings/smtp", /E-mail/, "88-smtp", 1100],
  ["/settings/install", "Installation check", "86-install-check", 1400],
]) {
  await open(erik, path, heading)
  await shot(erik, name, { height })
}
await open(erik, "/settings/consent-mail", "Consent by e-mail")
for (const [label, text] of [["Address for replies", "consent@example.se"], ["Incoming mail server (IMAP)", "imap.example.se"], ["User name", "consent@example.se"]])
  await erik.getByLabel(label).fill(text)
await shot(erik, "123-consent-mail-settings", { height: 1000 })
await open(erik, "/admin/secdash", "Security dashboard")
await erik.getByRole("button", { name: "Choose panels" }).click()
await shot(erik, "85-secdash-choose", { height: 1150 })
await open(erik, "/admin/people", "People")
await erik.getByPlaceholder(/YYYYMMDD/).fill("19850412-2387")
await shot(erik, "77-pnr-invalid", { height: 1000 })
await person(erik, "Anna Lindqvist")
await shot(erik, "78-directory-accounts", { height: 1200 })
await dialog(erik).getByRole("button", { name: /Replace lost methods/ }).first().click()
await pick(erik, "ID document you checked", /Passport/)
await dialog(erik).getByRole("button", { name: "Issue code" }).click()
await dialog(erik).getByRole("button", { name: "Done" }).waitFor()
await shot(erik, "44-code-issued", { height: 1000 })

// Let issuers hand out enrolment codes, for the picture of an issuer doing so
await open(erik, "/settings/policy", "Security policy")
await erik.getByRole("switch", { name: "Issuers may issue enrolment codes for users" }).click()
await erik.getByRole("button", { name: "Save policy" }).last().click()
await erik.waitForLoadState("networkidle")

// The desk: an issuer at one site
const sara = await enrolAdmin("adm-sara", "S4RA7-GVARD-N7KQ2-2026Q")
await shot(sara, "60-issuer-people", { height: 760 })
await person(sara, "Anna Lindqvist")
await shot(sara, "61-issuer-person")
await dialog(sara).getByRole("button", { name: "Give access" }).click()
await pick(sara, "Place", /./)
await pick(sara, "Zone", "Parking")
await shot(sara, "63-give-access")
await person(sara, "Anna Lindqvist")
await dialog(sara).getByRole("button", { name: "Reissue card" }).click()
await dialog(sara).getByText("Personnummer").first().waitFor()
await shot(sara, "75-identity-check-reissue", { height: 1150 })
await pick(sara, "Why", /Lost/)
await shot(sara, "62-reissue-lost", { height: 1150 })
await person(sara, "Anna Lindqvist")
await dialog(sara).getByRole("button", { name: /Replace lost methods|Enrolment code/ }).first().click()
await dialog(sara).getByText("ID document you checked").waitFor()
await shot(sara, "74-issuer-enrolment", { height: 1000 })
await person(sara, "Jonas Ek")
await dialog(sara).getByRole("button", { name: "Reissue card" }).click()
await pick(sara, "Why", /Damaged/)
await pick(sara, "Card type", /Temporary/)
await shot(sara, "70-issue-temporary", { height: 1200 })
await pick(sara, "Card type", /Standard/)
await dialog(sara).getByLabel(/Notes/).fill("Photo on file does not match well. Came with a colleague who answered the questions.")
await dialog(sara).getByText("Report security").click()
await dialog(sara).getByText("Hold card until approval").click()
await shot(sara, "81-issuer-report-hold", { height: 1200 })
await dialog(sara).getByRole("button", { name: /Order card/ }).click()
await open(sara, "/admin/secdash", "Security dashboard")
await shot(sara, "89-secdash-issuer", { height: 760 })

// Back to the admin, who now has a report to follow up
await open(erik, "/admin/reports", "Security reports")
await shot(erik, "82-security-reports", { height: 1000 })

// A printed card that waits for the consent of its holder
await open(erik, "/admin/cards", "Card printing")
await erik.getByText("8MRW-5JH7").click()
await dialog(erik).getByRole("button", { name: "Print card" }).click()
await dialog(erik).getByText("Consent: GDPR").waitFor()
await shot(erik, "101-consent-at-hand-over", { height: 1200 })

// The own company accepts its agreement: the tick for personal data becomes optional, and the text is still shown
await open(erik, "/settings/org-agreements", "Organisation agreements")
await shot(erik, "142-settings-organisation-agreements", { height: 760 })
await erik.getByRole("row", { name: /own company/ }).getByRole("button").click()
for (const k of [0, 1, 2]) await dialog(erik).getByRole("checkbox").nth(k).check()
await dialog(erik).getByLabel("Företrädarens namn").fill("Eva Sand")
await dialog(erik).getByLabel("Titel").fill("Säkerhetschef")
await dialog(erik).getByRole("button", { name: "Godkänn avtalet" }).click()
await dialog(erik).getByRole("button", { name: "End the agreement" }).waitFor()
await open(erik, "/admin/cards", "Card printing")
await erik.getByText("8MRW-5JH7").click()
await dialog(erik).getByRole("button", { name: "Show on this screen" }).click()
await dialog(erik).getByText("Din organisation har ett eget avtal").waitFor()
await dialog(erik).getByRole("checkbox").nth(1).check()
await shot(erik, "143-consent-optional", { height: 1250 })
await dialog(erik).getByRole("button", { name: "Jag samtycker", exact: true }).click()
await dialog(erik).getByText("Ditt svar är sparat").waitFor()
await erik.keyboard.press("Escape")
await erik.getByText("not ticked (optional)").waitFor()
await shot(erik, "144-consent-not-ticked", { height: 1200 })
await open(erik, "/settings/policy", "Security policy")
await shot(erik, "145-policy-what-must-be-ticked", { height: 900, target: erik.locator('[data-slot="card"]', { hasText: "Consent before a card is handed over" }) })

// The issuing schedule: an admin sets the hours, and the desk places Sami, who has a card on the way
await open(erik, "/admin/schedule", "Issuing schedule")
await erik.getByRole("button", { name: "New schedule" }).click()
await dialog(erik).getByLabel("Name").fill("New cards, desk 2")
await dialog(erik).getByLabel(/Where to come/).fill("Reception, Building A1")
await dialog(erik).getByLabel("Week", { exact: true }).click()
await erik.getByRole("option").nth(2).click()
await dialog(erik).getByRole("button", { name: "Add break" }).click()
await shot(erik, "135-schedule-hours", { height: 1150 })
await open(sara, "/admin/schedule", "Issuing schedule")
await sara.getByRole("link", { name: "New cards" }).click()
await sara.getByText("Jonas Ek").waitFor()
await shot(sara, "136-schedule-day", { height: 1000 })
await sara.getByRole("button", { name: "Place a person at 08:20" }).click()
await dialog(sara).getByRole("button", { name: /Sami Laine/ }).click()
await dialog(sara).getByLabel(/E-mail/).fill("sami.laine@example.com")
await shot(sara, "137-schedule-place", { height: 760 })
await dialog(sara).getByRole("button", { name: "Book the time" }).click()
await sara.getByText("Sami Laine").waitFor()
await sara.getByRole("button", { name: /^Week/ }).first().click()
await shot(sara, "138-schedule-week", { height: 1000 })

// Several sites: the choice of site, an admin of one site, and settings, zones and rights per site
await open(erik, "/settings/admins", "Admin rights")
await erik.getByRole("button", { name: "Give admin rights" }).click()
await dialog(erik).getByLabel("Employee").fill("Omar")
await dialog(erik).getByRole("button", { name: "Omar Haddad" }).click()
await pick(erik, "Role", /Issuer/)
await dialog(erik).getByLabel("Site South").check()
await shot(erik, "128-give-admin-right", { height: 1000 })
await dialog(erik).getByRole("button", { name: "Give right" }).click()
await erik.getByText("waits until a second person confirms it").waitFor()
await shot(erik, "16-settings-admins", { height: 1000 })
await open(erik, "/settings/policy", "Security policy")
await erik.getByRole("combobox", { name: "Applies to" }).click()
await erik.getByRole("option", { name: "Site South" }).click()
await erik.getByText("Settings for Site South").waitFor()
await shot(erik, "129-site-policy", { height: 1000 })
await open(erik, "/settings/policy", "Security policy")          // turning off a second approver waits for another admin
await erik.getByRole("switch", { name: "Card orders and reissues need a second person" }).click()
await erik.getByRole("button", { name: "Save policy" }).first().click()
await erik.getByText("wants to turn off the second approver for card orders").waitFor()
await shot(erik, "66-policy-second-approver", { height: 1150 })
await erik.getByRole("button", { name: "Take back" }).click()
await open(erik, "/settings/places", "Places and zones")
await erik.getByRole("button", { name: "Add zone" }).click()
await dialog(erik).getByLabel("Name").fill("Laboratory")
await pick(erik, "Used at", "Only Site North")
await pick(erik, "Letter on the card", /^D/)
await shot(erik, "130-add-zone", { height: 1000 })
await open(erik, "/admin/approvals", "Approvals")
await erik.setViewportSize({ width: 1360, height: 760 })        // a new size would close the menu
await erik.getByRole("combobox", { name: "Site" }).click()
await shot(erik, "131-site-choice", { height: 760 })
await erik.getByRole("option", { name: "Site South" }).click()
await erik.getByText("Safety round at the quay").waitFor()

const maja = await enrolAdmin("adm-maja", "M4JA8-S0VTH-W3KQ2-2026Q")
await shot(maja, "132-site-admin", { height: 1000 })
await person(maja, "Anna Lindqvist")
await shot(maja, "133-visitor-from-another-site", { height: 1000 })

await person(sara, "Jonas Ek")
await sara.getByRole("cell", { name: "C6TB-3MZ4" }).click()
await dialog(sara).getByRole("button", { name: "Stop card" }).click()
await dialog(sara).getByRole("button", { name: "Stop as lost" }).scrollIntoViewIfNeeded()
await shot(sara, "134-stop-card", { height: 1150, target: dialog(sara) })

await browser.close()
if (errors.length) { console.error("Errors on the pages:", errors); process.exit(1) }
