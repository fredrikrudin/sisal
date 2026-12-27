/** The frame around every signed-in page: menu, name, idle timer, switch user and sign-out. The menus are set in main.tsx. */

import { useEffect, useState, type ReactNode } from "react"
import { NavLink, Outlet, useLocation } from "react-router"
import { FileCheck, Info, LogOut, ShieldAlert, ShieldCheck, Timer, UserRound, UsersRound } from "lucide-react"
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert"
import { Avatar, AvatarFallback } from "@/components/ui/avatar"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Separator } from "@/components/ui/separator"
import {
  Sidebar, SidebarContent, SidebarFooter, SidebarGroup, SidebarGroupContent, SidebarGroupLabel, SidebarHeader,
  SidebarInset, SidebarMenu, SidebarMenuButton, SidebarMenuItem, SidebarProvider, SidebarTrigger,
} from "@/components/ui/sidebar"
import { useAuth } from "@/lib/auth"
import { CompanyLogo } from "@/lib/branding"

export type NavItem = { to: string; label: string; icon: ReactNode }
export type NavGroup = { label: string; items: NavItem[] }

/** The last group in every menu, on both sites. base is /user, /customer or /admin; the pages are in shared/. */
export const youGroup = (base: string): NavGroup => ({ label: "You and SISAL", items: [
  { to: `${base}/account`, label: "My account", icon: <UserRound /> },
  { to: `${base}/agreements`, label: "What I have agreed to", icon: <FileCheck /> },
  { to: `${base}/about`, label: "About this system", icon: <Info /> },
] })

/** The first letters of the first two names. */
export function initials(name: string) {
  return name.split(" ").map((p) => p[0]).slice(0, 2).join("").toUpperCase()
}

/** Counts down to the idle limit. For information only: the server ends the session. */
function SessionTimer({ seconds }: { seconds?: number }) {
  const [left, setLeft] = useState(seconds ?? 0)
  const { pathname } = useLocation()
  useEffect(() => setLeft(seconds ?? 0), [seconds, pathname])
  useEffect(() => {
    const t = setInterval(() => setLeft((s) => Math.max(0, s - 1)), 1000)
    return () => clearInterval(t)
  }, [])
  if (!seconds) return null
  const m = Math.floor(left / 60)
  return (
    <span className="text-muted-foreground flex items-center gap-1 text-xs tabular-nums" title="Signed out after this much inactivity">
      <Timer className="size-3.5" /> {m}:{String(left % 60).padStart(2, "0")}
    </span>
  )
}

/** Menu and header. tools is shown beside the badge. When view or the user changes, the page is loaded again. Asks the server for /me on every page change, which also counts as activity. */
export function AppShell({ product, groups, badge, tools, view }: { product: string; groups: NavGroup[]; badge?: ReactNode; tools?: ReactNode; view?: string }) {
  const { me, logout, refresh, switchUser } = useAuth()
  const { pathname } = useLocation()
  useEffect(() => { void refresh() }, [pathname, refresh])   // keeps the idle timer honest
  const name = me?.account?.name ?? ""
  return (
    <SidebarProvider>
      <Sidebar collapsible="icon">
        <SidebarHeader>
          <CompanyLogo className="mx-2 mt-1 mb-1 object-contain object-left group-data-[collapsible=icon]:hidden" />
          <div className="flex items-center gap-2 px-2 py-1.5">
            <div className="bg-primary text-primary-foreground flex size-8 shrink-0 items-center justify-center rounded-lg">
              <ShieldCheck className="size-4" />
            </div>
            <div className="grid leading-tight group-data-[collapsible=icon]:hidden">
              <span className="font-semibold" title="Secure Identity System Authentication and Logon">SISAL</span>
              <span className="text-muted-foreground text-xs">{product}</span>
            </div>
          </div>
        </SidebarHeader>
        <SidebarContent>
          {groups.map((g) => (
            <SidebarGroup key={g.label}>
              <SidebarGroupLabel>{g.label}</SidebarGroupLabel>
              <SidebarGroupContent>
                <SidebarMenu>
                  {g.items.map((item) => (
                    <SidebarMenuItem key={item.to}>
                      <SidebarMenuButton asChild tooltip={item.label}
                        isActive={pathname === item.to || (item.to.split("/").length > 2 && pathname.startsWith(item.to))}>
                        <NavLink to={item.to}>{item.icon}<span>{item.label}</span></NavLink>
                      </SidebarMenuButton>
                    </SidebarMenuItem>
                  ))}
                </SidebarMenu>
              </SidebarGroupContent>
            </SidebarGroup>
          ))}
        </SidebarContent>
        <SidebarFooter>
          <div className="flex items-center gap-2 px-1 py-1">
            <Avatar className="size-8 rounded-lg">
              <AvatarFallback className="rounded-lg">{initials(name)}</AvatarFallback>
            </Avatar>
            <div className="grid min-w-0 flex-1 leading-tight group-data-[collapsible=icon]:hidden">
              <span className="truncate text-sm font-medium">{name}</span>
              <span className="text-muted-foreground truncate text-xs">{me?.account?.org ?? me?.account?.username}</span>
            </div>
          </div>
        </SidebarFooter>
      </Sidebar>
      <SidebarInset>
        <header className="bg-background/80 sticky top-0 z-10 flex h-14 items-center gap-2 border-b px-4 backdrop-blur">
          <SidebarTrigger className="-ml-1" />
          <Separator orientation="vertical" className="mr-2 data-[orientation=vertical]:h-4" />
          {badge}
          {tools}
          <div className="ml-auto flex items-center gap-3">
            <SessionTimer seconds={me?.expires_in} />
            {me?.portal !== "site" && me?.account?.admin_kind !== "emergency" && <Button variant="ghost" size="sm" onClick={() => void switchUser().catch(() => refresh())}
              title="Locks your session, so that somebody else can sign in. You stay signed in.">
              <UsersRound /> <span className="max-sm:sr-only">Switch user</span>
              {!!me?.others_count && <Badge variant="secondary" aria-label={`${me.others_count} more signed in`}>+{me.others_count}</Badge>}
            </Button>}
            <Button variant="ghost" size="sm" onClick={() => void logout()}>
              <LogOut /> Sign out
            </Button>
          </div>
        </header>
        {me?.tampered && (
          <Alert variant="destructive" className="mx-4 mt-4 w-auto md:mx-8">
            <ShieldAlert />
            <AlertTitle>SISAL may have been tampered with</AlertTitle>
            <AlertDescription>Its pages or code do not match the signed release. Do not enter personal data, and tell whoever is responsible for the server now.
              {me.account?.every_site && me.account.admin_role === "admin" && " The files are named on the Security dashboard, under Pages and code."}</AlertDescription>
          </Alert>
        )}
        <main key={`${me?.account?.username} ${view ?? ""}`} className="mx-auto w-full max-w-6xl flex-1 p-4 md:p-8">
          <Outlet />
        </main>
      </SidebarInset>
    </SidebarProvider>
  )
}
