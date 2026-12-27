/** Who is signed in, for the whole app. */

import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react"
import { api, onUnauthorised, setCsrf } from "./api"

/** The second factors that an account can use. */
export type Methods = { totp: boolean; passkey: boolean }
/** Somebody who is signed in in this browser, but locked until they prove their own second factor. */
export type Other = { ref: string; username: string; name: string; methods: Methods }

/** The answer from GET /api/auth/me. Which parts are present depends on the stage. */
export type Me = {
  stage: "anon" | "mfa" | "enroll" | "full"
  portal: "public" | "admin" | "site"               // site: the admin site on a site's own server
  csrf?: string
  methods?: Methods
  others?: Other[]                                   // on the sign-in page: who else is signed in in this browser
  quick?: boolean                                    // this computer is connected as a quick login screen
  others_count?: number                              // the same number, at every stage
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
  second_key?: boolean                               // stage mfa: the emergency account, and its first key is accepted
  emergency_due?: boolean                            // should be asked whether to set up the emergency account
  notice_due?: boolean                               // has not confirmed the notice shown at the first sign-in
  expires_in?: number
}

type Ctx = { me: Me | null; refresh: () => Promise<Me>; logout: () => Promise<void>; switchUser: () => Promise<void>; tellTabs: () => void }
const AuthContext = createContext<Ctx | null>(null)

/** Tells the other tabs of this site that somebody else may be signed in now. They share the cookie, so without this they would go
 *  on showing what the last person had open. */
const tabs = new BroadcastChannel("sisal-user")

/** Loads /me at the start, and again when a call finds that the session has ended or another tab has changed user. */
export function AuthProvider({ children }: { children: ReactNode }) {
  const [me, setMe] = useState<Me | null>(null)
  const refresh = useCallback(async () => {
    const m = await api.get<Me>("/api/auth/me")
    setCsrf(m.csrf)
    setMe(m)
    return m
  }, [])
  const tellTabs = useCallback(() => tabs.postMessage("changed"), [])
  const logout = useCallback(async () => {
    await api.post("/api/auth/logout").catch(() => undefined)
    setCsrf(null)
    tellTabs()
    await refresh()
  }, [refresh, tellTabs])
  const switchUser = useCallback(async () => {
    await api.post("/api/auth/switch")
    tellTabs()
    window.location.replace("/")                     // a new page, so that nothing of this person's is left in memory
  }, [tellTabs])
  useEffect(() => {
    refresh()
    const changed = () => void refresh()
    tabs.addEventListener("message", changed)
    const stop = onUnauthorised(changed)
    return () => { tabs.removeEventListener("message", changed); stop() }
  }, [refresh])
  return <AuthContext.Provider value={{ me, refresh, logout, switchUser, tellTabs }}>{children}</AuthContext.Provider>
}

/** me (null until loaded), refresh() after a sign-in step or a change, logout(), and switchUser(), which locks the session
 *  and shows the sign-in page. tellTabs() after a sign-in makes the other tabs follow. */
export function useAuth() {
  const c = useContext(AuthContext)
  if (!c) throw new Error("useAuth outside AuthProvider")
  return c
}
