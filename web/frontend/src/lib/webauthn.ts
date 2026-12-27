/** Passkeys in the browser. The server makes the challenge and checks the answer (sisal_web/auth.py).
 *
 *  A passkey can be on another device, and then the browser shows a QR code to scan with the phone. This is a part of the
 *  passkey standard (hybrid transport), not something of ours: the browser draws the code, and the phone proves over Bluetooth
 *  that it is near. A false page that shows the code to somebody else gets nowhere, which a QR code of our own could not
 *  prevent. So the server does the same check whatever device the passkey is on. */

import { startAuthentication, startRegistration } from "@simplewebauthn/browser"
import { api, setCsrf } from "./api"

/** The options from the server. With byQr the browser is asked to go straight to the QR code for a phone. It is a hint: a
 *  browser that does not know it shows its ordinary choice, where the phone is one of the lines. */
function parse(options: string, byQr?: boolean) {
  return { ...JSON.parse(options), ...(byQr ? { hints: ["hybrid"] } : {}) }
}

/** Sign in with a passkey. reason is for emergency accounts. */
export async function signInWithPasskey(reason?: string, byQr?: boolean) {
  const { options, csrf } = await api.post<{ options: string; csrf: string }>("/api/auth/passkey/options")
  setCsrf(csrf)
  const credential = await startAuthentication({ optionsJSON: parse(options, byQr) })
  return api.post<{ stage: string }>("/api/auth/passkey/verify", { credential, reason })
}

/** Continue as somebody who is signed in in this browser but locked. ref is from me.others. */
export async function resumeWithPasskey(ref: string, byQr?: boolean) {
  const { options } = await api.post<{ options: string }>("/api/auth/resume/options", { ref })
  const credential = await startAuthentication({ optionsJSON: parse(options, byQr) })
  return api.post<{ stage: string }>("/api/auth/resume/verify", { credential })
}

/** Register a new passkey, with byQr on a phone. signed_out is true after an enrolment: sign in again with it. */
export async function registerPasskey(name: string, byQr?: boolean) {
  const { options } = await api.post<{ options: string }>("/api/auth/passkey/register/options")
  const credential = await startRegistration({ optionsJSON: parse(options, byQr) })
  return api.post<{ ok: boolean; signed_out?: boolean }>("/api/auth/passkey/register/verify", { credential, name })
}

/** Step-up: prove one of your own passkeys again before changing your sign-in methods. */
export async function confirmWithPasskey(byQr?: boolean) {
  const { options } = await api.post<{ options: string; csrf: string }>("/api/auth/passkey/options")
  const credential = await startAuthentication({ optionsJSON: parse(options, byQr) })
  return api.post<{ ok: boolean }>("/api/auth/passkey/verify", { credential })
}

/** On the phone, after the scan of a code on a quick login screen. options came with the name of the person. */
export async function approveQuick(code: string, options: string) {
  const credential = await startAuthentication({ optionsJSON: parse(options) })
  return api.post<{ ok: boolean }>("/api/auth/quick/approve", { code, credential })
}

/** A cancelled or timed-out passkey prompt gets a plain message; other errors keep their own. */
export function passkeyError(e: unknown) {
  const err = e as Error
  if (err.name === "NotAllowedError") return "The passkey request was cancelled or timed out."
  return err.message
}

/** One of the two keys of a new pair for the emergency account. person_id is needed for the first pair only. */
export async function registerEmergencyKey(place: string, second: boolean, personId?: number) {
  const { options } = await api.post<{ options: string }>("/api/settings/emergency/pair/options", { second, person_id: personId })
  const credential = await startRegistration({ optionsJSON: parse(options) })
  return api.post<{ saved: boolean; number?: number }>("/api/settings/emergency/pair/verify", { credential, place })
}

/** Check that a key of the emergency account and its PIN work. Signs nobody in. */
export async function testEmergencyKey() {
  const { options } = await api.post<{ options: string }>("/api/settings/emergency/test/options")
  const credential = await startAuthentication({ optionsJSON: parse(options) })
  return api.post<{ number: number; name: string; place: string }>("/api/settings/emergency/test/verify", { credential })
}
