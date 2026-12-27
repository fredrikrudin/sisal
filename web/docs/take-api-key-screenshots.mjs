/** Takes the pictures of the API section and of the page for key holders (260 to 268) from a freshly started demo, as
 *  take-screenshots.mjs does for the rest. It is also a test of the whole flow in a real browser: it stops if a step does not work. */

import { ADMIN, PUBLIC, browser, dialog, enrolAdmin, errors, open, shot, visitor } from "./screenshot-tools.mjs"

const button = (page, name) => page.getByRole("button", { name, exact: true })
const status = async (key) => (await fetch(`${PUBLIC}/api/verify/v1/vehicle`, {
  method: "POST", headers: { Authorization: `Bearer ${key}`, "Content-Type": "application/json" }, body: JSON.stringify({ plate: "DEM 01A" }) })).status
function check(ok, what) { if (!ok) throw new Error(what) }

const erik = await enrolAdmin("adm-erik", "E7RK2-ADM1N-S3T9P-2026Q")

// Invite somebody to a key for one site. E-mail is not set up in the demo, so the admin gets the link
async function invite(name, email, company, system, rights, site, picture) {
  await open(erik, "/settings/api/invitations", "Invitations")
  await button(erik, "Invite someone").click()
  const d = dialog(erik)
  for (const [label, text] of [["Name", name], ["Company", company], ["E-mail", email], ["System the key is for", system]]) await d.getByLabel(label, { exact: true }).fill(text)
  for (const r of rights) await d.getByRole("checkbox", { name: new RegExp(`^${r}`) }).check()
  await d.getByRole("checkbox", { name: site }).check()
  if (picture) await shot(erik, picture, { height: 1080 })
  await button(erik, "Send invitation").click()
  const link = await dialog(erik).locator("code").innerText()
  return link
}
const link = await invite("Kim Berg", "kim.berg@example.com", "Parkeringsteknik AB", "Barrier at the south gate", ["Look up vehicles"], "Site South", "260-api-invite")
await shot(erik, "261-api-invite-link", { target: dialog(erik) })
await button(erik, "Done").click()

// Kim signs up with a passkey, and sees the key once
const kim = await visitor(PUBLIC)
await kim.goto(link)
await kim.getByRole("button", { name: "Register passkey and get the key" }).waitFor()
await shot(kim, "262-api-sign-up", { height: 940 })
await kim.getByRole("button", { name: "Register passkey and get the key" }).click()
await kim.getByText("Your API key").waitFor()
const first = await kim.locator("code").first().innerText()
check(first.startsWith("svk_") && await status(first) === 200, "the first key does not work")
await button(kim, "I have saved it").click()
await kim.getByRole("heading", { name: "My API keys" }).waitFor()

// Kim gets a new key. The old one works beside it until Kim stops it
await button(kim, "Get a new key").click()
await shot(kim, "263-api-reissue", { target: dialog(kim) })
await button(kim, "Get the new key").click()
await dialog(kim).getByText("Copy the key now").waitFor()
const second = await dialog(kim).locator("code").first().innerText()
await button(kim, "I have saved it").click()
await kim.getByText("Old key works until").waitFor()
check(await status(first) === 200 && await status(second) === 200, "both keys should work")
await shot(kim, "264-api-my-keys", { height: 560 })
await button(kim, "Stop the old key now").click()
await button(kim, "Stop the old key now").waitFor({ state: "detached" })
check(await status(first) === 401 && await status(second) === 200, "the old key should have stopped")

// Out and in again with the passkey
await button(kim, "Sign out").click()
await button(kim, "Sign in with passkey").click()
await kim.getByRole("heading", { name: "My API keys" }).waitFor()

// The API section
await invite("Lena Falk", "lena.falk@example.com", "Utbildarna AB", "Course system", ["Driver permit clearance"], "Site North")
await button(erik, "Done").click()
await erik.getByText("Lena Falk").waitFor()
await shot(erik, "265-api-invitations", { height: 620 })
await open(erik, "/settings/api/overview", "API overview")
await shot(erik, "266-api-overview", { height: 1120 })
await open(erik, "/settings/api/keys", "API keys")
await erik.getByText("Barrier at the south gate").waitFor()
await shot(erik, "56-verify-clients", { height: 700 })
await erik.getByRole("button", { name: "Change Barrier at the south gate" }).click()
await shot(erik, "267-api-change", { height: 1000 })
await dialog(erik).getByRole("checkbox", { name: "Site North" }).check()
await button(erik, "Save").click()
await erik.getByText("Site North, Site South").waitFor()
await open(erik, "/settings/api/people", "Key holders")
await erik.getByText("kim.berg@example.com").waitFor()
await shot(erik, "268-api-holders", { height: 460 })

// Revoking stops the key at once
await open(erik, "/settings/api/keys", "API keys")
await erik.getByRole("button", { name: "Revoke Barrier at the south gate" }).click()
await button(erik, "Revoke the key").click()
await erik.getByText("revoked").waitFor()
check(await status(second) === 401, "the key should have stopped")
await kim.reload()
await kim.getByText("revoked").waitFor()

await browser.close()
if (errors.length) { console.error(errors); process.exit(1) }
