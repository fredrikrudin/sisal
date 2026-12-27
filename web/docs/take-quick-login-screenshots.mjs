/** Takes the pictures of the quick login screen (149 to 153) from a freshly started demo, as take-screenshots.mjs does for the rest.
 *  Start the demo with SISAL_PHONE_HOST=phone.admin.localhost too, so that the phone uses the host it has in production.
 *  Six issuers register a passkey, a computer is connected, and Sara and Elin scan with a phone. It is also a test of the whole flow in
 *  a real browser: it stops if a step does not work. */

import { OUT, browser, enrolAdmin, errors, open, shot } from "./screenshot-tools.mjs"

const erik = await enrolAdmin("adm-erik", "E7RK2-ADM1N-S3T9P-2026Q")
const sara = await enrolAdmin("adm-sara", "S4RA7-GVARD-N7KQ2-2026Q")

// The quick login screen: six issuers with a passkey, a connected computer, and Sara's phone
const issuers = { sara, nils: "N1RS6-GVARD-K2WQ7-2026Q", elin: "E3RN5-GVARD-P8KQ2-2026Q", amir: "AM1R7-GVARD-T4KQ9-2026Q", tove: "T0VE2-GVARD-H6KQ3-2026Q", karl: "KAR12-GVARD-W5KQ8-2026Q" }
for (const [name, code] of Object.entries(issuers)) if (typeof code === "string") issuers[name] = await enrolAdmin(`adm-${name}`, code)
await open(erik, "/settings/quick-screens", "Quick login screens")
await shot(erik, "149-quick-login-settings", { height: 860 })
await erik.getByRole("button", { name: "Use this computer" }).click()
await erik.getByText("This computer", { exact: true }).waitFor()
const desk = erik
let links = []                                                    // what the QR codes say; the demo cannot be reached from a real phone
desk.on("response", async (r) => { if (r.url().endsWith("/quick/codes") && r.ok()) links = (await r.json()).people })
await desk.getByRole("button", { name: "Sign out" }).click()
await desk.getByRole("heading", { name: "Log in" }).waitFor()
await desk.getByText("Sara Lund").waitFor()
await shot(desk, "150-quick-login", { height: 860 })

/** The issuer scans the code beside their name and approves. Pictures are taken on the way for the first one. */
async function scan(page, name, pictures) {
  await page.setViewportSize({ width: 390, height: 760 })
  await page.goto("about:blank")
  await page.goto(links.find((p) => p.name === name).link)
  await page.getByRole("heading", { name }).waitFor()
  if (pictures) {
    await page.waitForLoadState("networkidle")
    await page.screenshot({ path: `${OUT}151-quick-login-phone.png` })
    await desk.getByText("Approve on your phone", { exact: true }).waitFor()
    await shot(desk, "152-quick-login-scanned", { height: 860 })
  }
  await page.getByRole("button", { name: "Approve" }).click()
  await page.getByRole("heading", { name: "Approved" }).waitFor()
  await desk.getByRole("button", { name: "Switch user" }).waitFor()
}
await scan(sara, "Sara Lund", true)
await desk.getByRole("button", { name: "Switch user" }).click()
await desk.getByRole("heading", { name: "Switch user" }).waitFor()
await desk.getByText("Elin Sandberg").waitFor()
await scan(issuers.elin, "Elin Sandberg")
await desk.getByRole("button", { name: "Switch user" }).click()
await desk.getByRole("button", { name: "Sign out everyone" }).waitFor()
await shot(desk, "153-quick-login-switch", { height: 860 })

await browser.close()
if (errors.length) { console.error("Errors on the pages:", errors); process.exit(1) }
