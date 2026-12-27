/** Entry point of the admin site (admin.html): menu and routes.
 *  Hiding a page here is only for the look. The server checks the role on every call (deps.py). */

import { StrictMode } from "react"
import { createRoot } from "react-dom/client"
import { BrowserRouter, Navigate, Route, Routes, useLocation } from "react-router"
import {
  Archive, BellRing, Building2, Cable, CalendarClock, CheckCheck, CreditCard, Image as ImageIcon, Printer, DoorClosed, LayoutDashboard, Layers, ScrollText, Server, ShieldCheck, UserCog, Users, Network, ShieldAlert, ShieldHalf, Database, Mail, ClipboardCheck, Car, IdCard, MonitorCheck, MailCheck, ScanLine, MailQuestion, Handshake, QrCode, Siren, UserRoundSearch, KeyRound, MailPlus, Contact, Webhook } from "lucide-react"
import "@/index.css"
import { Badge } from "@/components/ui/badge"
import { TooltipProvider } from "@/components/ui/tooltip"
import { AuthProvider, useAuth } from "@/lib/auth"
import { BrandingProvider } from "@/lib/branding"
import { AboutPage } from "@/shared/about"
import { AgreementsPage } from "@/shared/agreements"
import { AppShell, youGroup, type NavGroup } from "@/shared/app-shell"
import { Loading } from "@/shared/bits"
import { LoginPage } from "@/shared/login"
import { NoticePage } from "@/shared/notice"
import { SecurityPage } from "@/shared/security-page"
import { Approvals, Dashboard, People } from "./admin-pages"
import { CardQueue } from "./cards"
import { Guests } from "./guests"
import { GuestStatus } from "./guest-status"
import { ConsentMailPage } from "./consent-mail"
import { MailLogPage } from "./mail-log"
import { ScannerProvider, ScanPage, StaffScan } from "./scan"
import { ScannerTest } from "./scanner-test"
import { OrgAgreementsPage } from "./org-agreements"
import { EmergencyPage, EmergencyStep } from "./emergency"
import { PermitLevelsPage } from "./permits"
import { QuickPhone } from "@/phone/approve"
import { QuickLogin } from "./quick-login"
import { QuickScreens } from "./quick-screens"
import { SchedulePage, Schedules } from "./schedule"
import { SecurityDashboard } from "./secdash"
import { DatabasePage, InstallCheckPage, SmtpPage } from "./system-pages"
import { SecurityLog } from "./security-log"
import { SecurityReports } from "./security-reports"
import { OfflineVisits } from "./offline-visits"
import { SiteAlarmPage } from "./site-alarm"
import { SiteStatusPage } from "./site-status"
import { DirectoriesPage } from "./directories-page"
import { ApiInvitations, ApiKeys, ApiOverview, ApiPeople } from "./api-keys"
import { AttachServerPage } from "./attach-server"
import { BackupPage } from "./backup"
import { BrandingPage } from "./branding-page"
import { AdminRights } from "./admin-rights"
import { CardsAndLogins, Doors, Groups, SecurityPolicy } from "./settings-pages"
import { Places, Sites, SiteSelector, useSiteChoice } from "./sites"

/** Settings that are the same at every site, so only for an admin who works with all of them. */
const EVERY_SITE_ONLY = ["/settings/emergency", "/settings/branding", "/settings/consent-mail", "/settings/directories", "/settings/org-agreements", "/settings/database", "/settings/backup", "/settings/install"]

/** Issuers get a shorter menu; the settings appear only with the setup right. */
function App() {
  const { me } = useAuth()
  const choice = useSiteChoice()
  // What a phone opens when it scans a code on a quick login screen, when it has no host of its own. The phone is not signed in
  const path = useLocation().pathname
  if (path === "/quick") return <QuickPhone />
  if (!me) return <Loading />
  if (me.stage === "anon" && me.quick) return <QuickLogin />
  if (me.stage !== "full") return <LoginPage portal="admin" />
  if (me.notice_due) return <NoticePage />
  if (me.emergency_due && path !== "/settings/emergency") return <EmergencyStep />
  const setup = !!me.account?.may_setup
  const issuer = me.account?.admin_role === "issuer"
  const everySite = !!me.account?.every_site
  const groups: NavGroup[] = issuer ? [
    { label: "Issuer", items: [
      { to: "/admin/people", label: "People", icon: <Users /> },
      { to: "/admin/scan", label: "Scan a card", icon: <ScanLine /> },
      { to: "/admin/guests", label: "Guests", icon: <IdCard /> },
      { to: "/admin/guest-status", label: "Guest status", icon: <MonitorCheck /> },
      { to: "/admin/approvals", label: "Approvals", icon: <CheckCheck /> },
      { to: "/admin/cards", label: "Card printing", icon: <Printer /> },
      { to: "/admin/schedule", label: "Issuing schedule", icon: <CalendarClock /> },
      { to: "/admin/secdash", label: "Security dashboard", icon: <ShieldHalf /> },
    ] },
  ] : [
    { label: "Administration", items: [
      { to: "/admin", label: "Overview", icon: <LayoutDashboard /> },
      { to: "/admin/people", label: "People", icon: <Users /> },
      { to: "/admin/scan", label: "Scan a card", icon: <ScanLine /> },
      { to: "/admin/guests", label: "Guests", icon: <IdCard /> },
      { to: "/admin/guest-status", label: "Guest status", icon: <MonitorCheck /> },
      { to: "/admin/approvals", label: "Approvals", icon: <CheckCheck /> },
      { to: "/admin/cards", label: "Card printing", icon: <Printer /> },
      { to: "/admin/schedule", label: "Issuing schedule", icon: <CalendarClock /> },
      { to: "/admin/secdash", label: "Security dashboard", icon: <ShieldHalf /> },
      { to: "/admin/reports", label: "Security reports", icon: <ShieldAlert /> },
      { to: "/admin/site-status", label: "Site servers", icon: <Cable /> },
      { to: "/admin/offline-visits", label: "Offline visits", icon: <UserRoundSearch /> },
      { to: "/admin/log", label: "Security log", icon: <ScrollText /> },
    ] },
  ]
  if (setup)
    groups.push({ label: "API", items: [
      { to: "/settings/api/overview", label: "API overview", icon: <Webhook /> },
      { to: "/settings/api/keys", label: "API keys", icon: <KeyRound /> },
      { to: "/settings/api/invitations", label: "Invitations", icon: <MailPlus /> },
      { to: "/settings/api/people", label: "Key holders", icon: <Contact /> },
    ] }, { label: "Setup and settings", items: [
      { to: "/settings/places", label: "Places and zones", icon: <Building2 /> },
      { to: "/settings/doors", label: "Doors", icon: <DoorClosed /> },
      { to: "/settings/groups", label: "Access groups", icon: <Layers /> },
      { to: "/settings/cards", label: "Cards and sign-in", icon: <CreditCard /> },
      { to: "/settings/branding", label: "Company and logo", icon: <ImageIcon /> },
      { to: "/settings/directories", label: "Directories", icon: <Network /> },
      { to: "/settings/permits", label: "Driver permits", icon: <Car /> },
      { to: "/settings/admins", label: "Admin rights", icon: <UserCog /> },
      { to: "/settings/emergency", label: "Emergency account", icon: <Siren /> },
      { to: "/settings/quick-screens", label: "Quick login screens", icon: <QrCode /> },
      { to: "/settings/sites", label: "Sites", icon: <Server /> },
      { to: "/settings/policy", label: "Security policy", icon: <ShieldCheck /> },
      { to: "/settings/database", label: "Database", icon: <Database /> },
      { to: "/settings/backup", label: "Backup", icon: <Archive /> },
      { to: "/settings/smtp", label: "E-mail", icon: <Mail /> },
      { to: "/settings/site-alarm", label: "Site alarm by e-mail", icon: <BellRing /> },
      { to: "/settings/mail-log", label: "Sent e-mail", icon: <MailCheck /> },
      { to: "/settings/consent-mail", label: "Consent by e-mail", icon: <MailQuestion /> },
      { to: "/settings/org-agreements", label: "Organisation agreements", icon: <Handshake /> },
      { to: "/settings/install", label: "Installation check", icon: <ClipboardCheck /> },
    ].filter((i) => everySite || !EVERY_SITE_ONLY.includes(i.to)) })
  groups.push(youGroup("/admin"))
  const badge = me.account?.admin_kind === "emergency"
    ? <Badge variant="destructive">Emergency account. This session is reviewed.</Badge>
    : <Badge variant="secondary">{issuer ? "Issuer" : "Admin"}</Badge>
  return (
    <Routes>
      <Route element={<ScannerProvider><AppShell product="Administration" groups={groups} badge={badge} tools={<SiteSelector {...choice} />} view={choice.site ?? ""} /></ScannerProvider>}>
        <Route path="/admin" element={issuer ? <Navigate to="/admin/people" replace /> : <Dashboard />} />
        <Route path="/admin/people" element={<People />} />
        <Route path="/admin/guests" element={<Guests />} />
        <Route path="/admin/guest-status" element={<GuestStatus />} />
        <Route path="/admin/approvals" element={<Approvals />} />
        <Route path="/admin/cards" element={<CardQueue />} />
        <Route path="/admin/schedule" element={<Schedules />} />
        <Route path="/admin/schedule/:id" element={<SchedulePage />} />
        <Route path="/admin/scan" element={<ScanPage />} />
        <Route path="/admin/scan/:ref" element={<StaffScan />} />
        <Route path="/admin/scanner-test" element={<ScannerTest />} />
        {!issuer && <Route path="/admin/log" element={<SecurityLog />} />}
        {!issuer && <Route path="/admin/reports" element={<SecurityReports />} />}
        {!issuer && <Route path="/admin/site-status" element={<SiteStatusPage />} />}
        {!issuer && <Route path="/admin/offline-visits" element={<OfflineVisits />} />}
        <Route path="/admin/account" element={<SecurityPage />} />
        <Route path="/admin/agreements" element={<AgreementsPage />} />
        <Route path="/admin/about" element={<AboutPage />} />
        <Route path="/admin/secdash" element={<SecurityDashboard />} />
        {setup && (
          <>
            <Route path="/settings/places" element={<Places />} />
            <Route path="/settings/doors" element={<Doors />} />
            <Route path="/settings/groups" element={<Groups />} />
            <Route path="/settings/cards" element={<CardsAndLogins />} />
            <Route path="/settings/api/overview" element={<ApiOverview />} />
            <Route path="/settings/api/keys" element={<ApiKeys />} />
            <Route path="/settings/api/invitations" element={<ApiInvitations />} />
            <Route path="/settings/api/people" element={<ApiPeople />} />
            <Route path="/settings/branding" element={<BrandingPage />} />
            <Route path="/settings/directories" element={<DirectoriesPage />} />
            <Route path="/settings/permits" element={<PermitLevelsPage />} />
            <Route path="/settings/database" element={<DatabasePage />} />
            <Route path="/settings/backup" element={<BackupPage />} />
            <Route path="/settings/smtp" element={<SmtpPage />} />
            <Route path="/settings/site-alarm" element={<SiteAlarmPage />} />
            <Route path="/settings/mail-log" element={<MailLogPage />} />
            <Route path="/settings/consent-mail" element={<ConsentMailPage />} />
            <Route path="/settings/org-agreements" element={<OrgAgreementsPage />} />
            <Route path="/settings/install" element={<InstallCheckPage />} />
            <Route path="/settings/admins" element={<AdminRights />} />
            <Route path="/settings/emergency" element={<EmergencyPage />} />
            <Route path="/settings/quick-screens" element={<QuickScreens />} />
            <Route path="/settings/sites" element={<Sites />} />
            {everySite && <Route path="/settings/sites/attach/:id?" element={<AttachServerPage />} />}
            <Route path="/settings/policy" element={<SecurityPolicy />} />
          </>
        )}
      </Route>
      <Route path="*" element={<Navigate to="/admin" replace />} />
    </Routes>
  )
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <AuthProvider>
      <BrandingProvider>
      <TooltipProvider>
        <BrowserRouter><App /></BrowserRouter>
      </TooltipProvider>
      </BrandingProvider>
    </AuthProvider>
  </StrictMode>,
)
