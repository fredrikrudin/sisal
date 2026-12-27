/** Takes the pictures of the API section and of the page for key holders (260 to 273) from a freshly started demo, as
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
await invite("Lena Falk", "sofia.falk@example.com", "Utbildarna AB", "Course system", ["Driver permit clearance"], "Site North")
await button(erik, "Done").click()
await erik.getByText("Lena Falk").waitFor()
await shot(erik, "265-api-invitations", { height: 620 })
await open(erik, "/settings/api/overview", "API overview")
await shot(erik, "266-api-overview", { height: 1420 })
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

// Revoking stops the key at once
await open(erik, "/settings/api/keys", "API keys")
await erik.getByRole("button", { name: "Revoke Barrier at the south gate" }).click()
await button(erik, "Revoke the key").click()
await erik.getByText("revoked").waitFor()
check(await status(second) === 401, "the key should have stopped")
await kim.reload()
await kim.getByText("revoked").waitFor()

// Sofia registers without an invitation. The demo has no mail server, so the link is on the page
const sofia = await visitor(PUBLIC)
const active = async (key, qr) => (await fetch(`${PUBLIC}/api/verify/v1/active`, {
  method: "POST", headers: { Authorization: `Bearer ${key}`, "Content-Type": "application/json" }, body: JSON.stringify({ qr }) }))
await sofia.goto("/api-keys")
await sofia.getByRole("link", { name: "Register" }).click()
for (const [label, text] of [["Name", "Sofia Ek"], ["Company", "Ek Bevakning AB"], ["E-mail", "sofia.ek@example.com"]]) await sofia.getByLabel(label, { exact: true }).fill(text)
await shot(sofia, "269-api-register", { height: 860 })
await button(sofia, "Register").click()
await sofia.getByRole("link", { name: "Confirm the address" }).click()
await button(sofia, "Register passkey").click()
await sofia.getByRole("heading", { name: "My API keys" }).waitFor()
await button(sofia, "New key").click()
await sofia.getByLabel("System that will use it").fill("Gate at the construction site")
await button(sofia, "Create key").click()
await dialog(sofia).getByText("Copy the key now").waitFor()
const own = await dialog(sofia).locator("code").first().innerText()
await shot(sofia, "270-api-new-key", { target: dialog(sofia) })
await button(sofia, "I have saved it").click()
const no = await active(own, "A".repeat(24))
check(no.status === 200 && await no.text() === '{"active":false}' && await status(own) === 403, "a new key should get only yes or no")
await shot(sofia, "271-api-my-page", { height: 1130 })
await button(sofia, "Ask for more").click()
await dialog(sofia).getByRole("checkbox", { name: /^Look up vehicles/ }).check()
await dialog(sofia).getByLabel(/^What do you need it for/).fill("The barrier at the south gate should open for your guests.")
await shot(sofia, "272-api-ask", { target: dialog(sofia) })
await button(sofia, "Send").click()
await sofia.getByText("You have asked for: Look up vehicles").waitFor()
await open(erik, "/settings/api/people", "Key holders")
await erik.getByRole("button", { name: "Access of Sofia Ek" }).click()
await dialog(erik).getByRole("checkbox", { name: /^Look up vehicles/ }).check()
await dialog(erik).getByRole("checkbox", { name: "Site South" }).check()
await shot(erik, "273-api-access", { target: dialog(erik), height: 1150 })
await button(erik, "Give access").click()
await dialog(erik).waitFor({ state: "detached" })
check(await status(own) === 200, "the key should have the new right")
await shot(erik, "268-api-holders", { height: 520 })
await sofia.reload()
await sofia.getByRole("button", { name: "Revoke" }).click()
await button(sofia, "Revoke the key").click()
await sofia.getByText("revoked").waitFor()
check((await active(own, "A".repeat(24))).status === 401, "the key should have stopped")

await browser.close()
if (errors.length) { console.error(errors); process.exit(1) }
