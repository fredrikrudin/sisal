/** Who is signed in, for the whole app. */

import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react"
import { api, onUnauthorised, setCsrf } from "./api"

/** The answer from GET /api/auth/me. Which parts are present depends on the stage. */
export type Me = {
  stage: "anon" | "mfa" | "enroll" | "full"
  portal: "public" | "admin"
  csrf?: string
  methods?: { totp: boolean; passkey: boolean }
  account?: {
    username: string
    kind: "user" | "customer" | "admin"
    name: string
    may_setup: boolean
    admin_kind: string | null
    admin_role: "admin" | "issuer" | null
    every_site: boolean                              // an admin who works with every site
    sites: string[] | null                           // admins: the sites they work with
    org: string | null
  }
  tampered?: boolean                                 // admins: the pages or the code do not match the signed release
  mfa?: {
    totp: boolean
    password: boolean                                // false for admins, who only use passkeys
    passkeys: { id: string; name: string; created_at: string; last_used: string | null }[]
    fresh: boolean                                   // a factor was proven in the last 5 minutes
    history: { at: string; what: string; by: string }[]
  }
  enrol?: { purpose: "first" | "recovery"; totp_allowed: boolean }
  notice_due?: boolean                               // has not confirmed the notice shown at the first sign-in
  expires_in?: number
}

type Ctx = { me: Me | null; refresh: () => Promise<Me>; logout: () => Promise<void> }
const AuthContext = createContext<Ctx | null>(null)

/** Loads /me at the start, and again when a call finds that the session has ended. */
export function AuthProvider({ children }: { children: ReactNode }) {
  const [me, setMe] = useState<Me | null>(null)
  const refresh = useCallback(async () => {
    const m = await api.get<Me>("/api/auth/me")
    setCsrf(m.csrf)
    setMe(m)
    return m
  }, [])
  const logout = useCallback(async () => {
    await api.post("/api/auth/logout").catch(() => undefined)
    setCsrf(null)
    await refresh()
  }, [refresh])
  useEffect(() => {
    refresh()
    return onUnauthorised(() => void refresh())
  }, [refresh])
  return <AuthContext.Provider value={{ me, refresh, logout }}>{children}</AuthContext.Provider>
}

/** me (null until loaded), refresh() after a sign-in step or a change, and logout(). */
export function useAuth() {
  const c = useContext(AuthContext)
  if (!c) throw new Error("useAuth outside AuthProvider")
  return c
}
