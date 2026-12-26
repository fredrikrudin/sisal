/** Takes the pictures of the emergency account (186 to 192) from a freshly started demo, as take-screenshots.mjs does for the rest. It
 *  is also a test of the whole flow in a real browser, with software security keys: it stops if a step does not work. */

import { ADMIN, browser, dialog, enrolAdmin, errors, open, shot, visitor } from "./screenshot-tools.mjs"

/** Plugs a security key into the browser of a page. Without a credential it is a new, empty one. unplug() returns what is on it. */
async function plugIn(page, credential) {
  const cdp = await page.context().newCDPSession(page)
  await cdp.send("WebAuthn.enable")
  const { authenticatorId } = await cdp.send("WebAuthn.addVirtualAuthenticator", { options: {
    protocol: "ctap2", transport: "usb", hasResidentKey: true, hasUserVerification: true, isUserVerified: true, automaticPresenceSimulation: true } })
  if (credential) await cdp.send("WebAuthn.addCredential", { authenticatorId, credential })
  return { unplug: async () => {
    const { credentials } = await cdp.send("WebAuthn.getCredentials", { authenticatorId })
    await cdp.send("WebAuthn.removeVirtualAuthenticator", { authenticatorId })
    return credentials[0]
  } }
}
const button = (page, name) => page.getByRole("button", { name, exact: true })

/** Registers a pair in the open dialog, and returns the two keys. */
async function pair(page, places, picture) {
  await dialog(page).getByLabel("Key A will be kept").fill(places[0])
  await dialog(page).getByLabel("Key B will be kept").fill(places[1])
  if (picture) await shot(page, picture, { target: dialog(page) })
  const a = await plugIn(page)
  await button(page, "Register key A").click()
  await button(page, "Register key B").waitFor()
  const keyA = await a.unplug(), b = await plugIn(page)
  await button(page, "Register key B").click()
  await page.getByText("is registered. It works when").waitFor()
  return [keyA, await b.unplug()]
}

const erik = await enrolAdmin("adm-erik", "E7RK2-ADM1N-S3T9P-2026Q", false, true)
const karin = await enrolAdmin("adm-karin", "K4R1N-ADM1N-B7K2P-2026Q", false, true)

// The question at the first set-up, and the first pair
await erik.getByRole("heading", { name: "Set up an emergency account?" }).waitFor()
await shot(erik, "186-emergency-step", { height: 720 })
await button(erik, "Set it up now").click()
await button(erik, "Set it up").click()
await dialog(erik).getByLabel("Responsible person").fill("Anna")
await dialog(erik).getByRole("button", { name: "Anna Lindqvist" }).click()
const keys = await pair(erik, ["Safe in the reception, Site North", "Bank box in Solna"], "187-emergency-register")

// Another admin confirms. The question is not asked again
await open(karin, "/settings/emergency", "Emergency account")
await button(karin, "Confirm").waitFor()
await shot(karin, "188-emergency-confirm", { height: 760 })
await button(karin, "Confirm").click()
await karin.getByText("Pair 1 can be used from now on.").waitFor()

// A second pair, and a test of a key
await open(erik, "/settings/emergency", "Emergency account")
await button(erik, "Register another pair").click()
await pair(erik, ["Safe at Site South", "Law firm in Uppsala"])
await open(karin, "/settings/emergency", "Emergency account")
await button(karin, "Confirm").click()
await karin.getByText("Pair 2 can be used from now on.").waitFor()
await open(erik, "/settings/emergency", "Emergency account")
let key = await plugIn(erik, keys[0])
await button(erik, "Test a key").click()
await erik.getByText("Pair 1, key A works").waitFor()
keys[0] = await key.unplug()                                          // its counter has gone up
await shot(erik, "189-emergency-page", { height: 830 })

// The glass is broken: both keys, one after the other
const desk = await visitor(ADMIN, false)
await desk.goto("/")
await desk.getByRole("button", { name: "Nobody can sign in?" }).click()
await desk.getByLabel("Your user name, and what has happened").fill("adm-lisa: no admin can sign in after the server move")
await shot(desk, "190-emergency-sign-in", { height: 720 })
key = await plugIn(desk, keys[0])
await button(desk, "Use the first key").click()
await desk.getByRole("button", { name: "Use the second key" }).waitFor()
await shot(desk, "191-emergency-second-key", { height: 720 })
await key.unplug()
key = await plugIn(desk, keys[1])
await button(desk, "Use the second key").click()
await desk.getByRole("button", { name: "Jag har läst informationen" }).click()
await desk.getByText("Emergency account. This session is reviewed.").waitFor()
await open(desk, "/settings/emergency", "Emergency account")
if (await button(desk, "Register another pair").count()) throw new Error("The emergency account may not change its own keys")

// The use waits for a review
await open(erik, "/settings/admins", "Admin rights")
await erik.getByText("no admin can sign in after the server move").waitFor()
await erik.getByText("Emergency account use").scrollIntoViewIfNeeded()
await shot(erik, "192-emergency-review", { height: 1250 })

await browser.close()
if (errors.length) { console.error("Errors on the pages:", errors); process.exit(1) }
