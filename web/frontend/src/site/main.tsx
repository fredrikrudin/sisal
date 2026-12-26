/** Entry point of the admin site on a site's own server (site.html): menu and routes. It must work when central SISAL cannot be
 *  reached, so it calls nothing but its own server (sisal_siteadmin/). Hiding a page here is only for the look. */

import { StrictMode } from "react"
import { createRoot } from "react-dom/client"
import { BrowserRouter, Navigate, Route, Routes } from "react-router"
import { Ban, DoorOpen, LayoutDashboard, ScanLine, ScrollText, UserPlus, Users } from "lucide-react"
import "@/index.css"
import { Badge } from "@/components/ui/badge"
import { TooltipProvider } from "@/components/ui/tooltip"
import { AuthProvider, useAuth } from "@/lib/auth"
import { AppShell, type NavGroup } from "@/shared/app-shell"
import { Loading } from "@/shared/bits"
import { LoginPage } from "@/shared/login"
import { CardPage, StopsPage } from "./cards"
import { DoorLog, Overview, StaffLog, StaffPage } from "./pages"
import { VisitorsPage } from "./visitors"

/** Issuers see the status, look up cards and stop them. The logs, and lifting a stop, are for admins. */
function App() {
  const { me } = useAuth()
  if (!me) return <Loading />
  if (me.stage !== "full") return <LoginPage portal="site" />
  const admin = me.account?.admin_role === "admin"
  const groups: NavGroup[] = [{ label: "This site", items: [
    { to: "/", label: "Overview", icon: <LayoutDashboard /> },
    { to: "/card", label: "Check a card", icon: <ScanLine /> },
    { to: "/stops", label: "Stopped here", icon: <Ban /> },
    { to: "/visitors", label: "Visitor cards", icon: <UserPlus /> },
    ...(admin ? [
      { to: "/doors", label: "Door log", icon: <DoorOpen /> },
      { to: "/log", label: "Staff log", icon: <ScrollText /> },
      { to: "/staff", label: "Who may sign in", icon: <Users /> },
    ] : []),
  ] }]
  return (
    <Routes>
      <Route element={<AppShell product="Site administration" groups={groups} badge={<Badge variant="secondary">{admin ? "Admin" : "Issuer"}</Badge>} />}>
        <Route path="/" element={<Overview admin={admin} />} />
        <Route path="/card" element={<CardPage admin={admin} />} />
        <Route path="/stops" element={<StopsPage admin={admin} />} />
        <Route path="/visitors" element={<VisitorsPage />} />
        {admin && <Route path="/doors" element={<DoorLog />} />}
        {admin && <Route path="/log" element={<StaffLog />} />}
        {admin && <Route path="/staff" element={<StaffPage />} />}
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  )
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <AuthProvider>
      <TooltipProvider>
        <BrowserRouter><App /></BrowserRouter>
      </TooltipProvider>
    </AuthProvider>
  </StrictMode>,
)
