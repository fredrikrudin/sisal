/** Takes the screenshots that the READMEs show, from a freshly started demo.
 *
 *    npm install --no-save playwright          (once, if you don't have it)
 *    SISAL_SCHEME=http SISAL_PORT=8000 SISAL_SERVE_STATIC=frontend/dist \
 *      uvicorn sisal_web.main:app --host 127.0.0.1 --port 8000
 *    node docs/take-screenshots.mjs            (restart the demo before every run: it uses the one-time codes)
 *
 *  Run it again after a change that is visible in the menus or on these pages. It overwrites pictures in
 *  docs/screenshots/. The cards, the scan pages, the logo, the guest and consent pages (90, 92 to 100), the vehicle symbols (139), the security log (107 to 109),
 *  the scanner pages (110 to 117, 125 to 127), the camera pages (118 to 122, with a drawn face as the camera), the backup page (154 to 160, by take-backup-screenshots.mjs), the emergency account (186 to 192, by take-emergency-screenshots.mjs), the consent mail (124) and the signed release (170, 171) are not
 *  included; they were taken by hand.
 *  The quick login screen (149 to 153) has a script of its own, take-quick-login-screenshots.mjs, since one address may only sign in
 *  ten times in 15 minutes.
 *  The passwords and codes are the public demo logins from README.md. Never point this at a real installation. */

import { PUBLIC, browser, dialog, enrolAdmin, errors, giveConsent, open, person, pick, shot, signIn, totp, visitor } from "./screenshot-tools.mjs"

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

// Site South has no contact. Stop a card that opens a door there, and then put the cable back
await maja.goto("/admin/people")
await maja.getByText("Omar Haddad").first().click()
await maja.getByText("5QJN-8XC3").click()
await maja.getByRole("button", { name: "Stop card" }).click()
await maja.getByRole("button", { name: "Stop as stolen" }).click()
await maja.getByText("can still open doors").first().waitFor()
await shot(maja, "216-stopped-card-still-open", { height: 1050 })
await open(maja, "/admin", "Overview")
await maja.getByText("Call the site").or(maja.getByText("can still open doors there")).first().waitFor()
await shot(maja, "217-overview-site-offline", { height: 700 })
await open(maja, "/admin/site-status", "Site servers")
await shot(maja, "215-site-offline", { height: 860 })
await maja.getByRole("button", { name: "Demo: put the cable back" }).click()
await maja.getByText("In contact and up to date.").waitFor()
await shot(maja, "218-site-back", { height: 560 })

// The option to get the alarm about sites by e-mail. The mail itself (245) was made by hand
await erik.goto("/settings/smtp")
await erik.getByLabel("Server", { exact: true }).fill("mail.example.com")
await erik.getByLabel("Sender address").fill("sisal@example.com")
await erik.getByRole("button", { name: "Save" }).click()
await erik.getByText("Saved.").waitFor()
await open(erik, "/settings/site-alarm", "Site alarm by e-mail")
await erik.getByLabel("Send to").fill("duty@example.com\nguard-south@example.com")
await erik.getByRole("switch", { name: "Send the alarm" }).click()
await erik.getByText("Turned on.").waitFor()
await shot(erik, "244-site-alarm", { height: 900 })

await browser.close()
if (errors.length) { console.error("Errors on the pages:", errors); process.exit(1) }
