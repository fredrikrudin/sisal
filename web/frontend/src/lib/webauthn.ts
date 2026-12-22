/** Passkeys in the browser. The server makes the challenge and checks the answer (sisal_web/auth.py). */

import { startAuthentication, startRegistration } from "@simplewebauthn/browser"
import { api, setCsrf } from "./api"

/** Sign in with a passkey. reason is for emergency accounts. */
export async function signInWithPasskey(reason?: string) {
  const { options, csrf } = await api.post<{ options: string; csrf: string }>("/api/auth/passkey/options")
  setCsrf(csrf)
  const credential = await startAuthentication({ optionsJSON: JSON.parse(options) })
  return api.post<{ stage: string }>("/api/auth/passkey/verify", { credential, reason })
}

/** Register a new passkey. signed_out is true after an enrolment: sign in again with it. */
export async function registerPasskey(name: string) {
  const { options } = await api.post<{ options: string }>("/api/auth/passkey/register/options")
  const credential = await startRegistration({ optionsJSON: JSON.parse(options) })
  return api.post<{ ok: boolean; signed_out?: boolean }>("/api/auth/passkey/register/verify", { credential, name })
}

/** Step-up: prove one of your own passkeys again before changing your sign-in methods. */
export async function confirmWithPasskey() {
  const { options } = await api.post<{ options: string; csrf: string }>("/api/auth/passkey/options")
  const credential = await startAuthentication({ optionsJSON: JSON.parse(options) })
  return api.post<{ ok: boolean }>("/api/auth/passkey/verify", { credential })
}
