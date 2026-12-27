/** Entry point of the public site (index.html): the user and customer views, and the scan page.
 *  No admin code may be imported here, so that it never reaches the public site. */

import { StrictMode } from "react"
import { createRoot } from "react-dom/client"
import { BrowserRouter, Navigate, Route, Routes, useLocation } from "react-router"
import { Activity, CreditCard, DoorOpen, FileText, Handshake, Home, IdCard, Users, Wallet } from "lucide-react"
import "@/index.css"
import { TooltipProvider } from "@/components/ui/tooltip"
import { AuthProvider, useAuth } from "@/lib/auth"
import { BrandingProvider } from "@/lib/branding"
import { AboutPage } from "@/shared/about"
import { AgreementsPage } from "@/shared/agreements"
import { AppShell, youGroup } from "@/shared/app-shell"
import { Loading } from "@/shared/bits"
import { LoginPage } from "@/shared/login"
import { NoticePage } from "@/shared/notice"
import { SecurityPage } from "@/shared/security-page"
import { ApiKeysPage, RegisterPage, SignUpPage } from "./api-keys"
import { ConsentPage } from "./consent"
import { CustomerAgreement, CustomerCosts, CustomerHome, CustomerOrders, CustomerStaff } from "./customer"
import { UserGuests } from "./guests"
import { ScanPage } from "./scan"
import { UserAccess, UserActivity, UserCards, UserHome } from "./user"

const userNav = [{ label: "My SISAL", items: [
  { to: "/user", label: "Overview", icon: <Home /> },
  { to: "/user/cards", label: "Cards", icon: <CreditCard /> },
  { to: "/user/access", label: "Access", icon: <DoorOpen /> },
  { to: "/user/guests", label: "My guests", icon: <IdCard /> },
  { to: "/user/activity", label: "Activity", icon: <Activity /> },
] }]

const customerNav = [{ label: "Your company", items: [
  { to: "/customer", label: "Overview", icon: <Home /> },
  { to: "/customer/staff", label: "Staff", icon: <Users /> },
  { to: "/customer/orders", label: "Orders", icon: <FileText /> },
  { to: "/customer/costs", label: "Costs", icon: <Wallet /> },
  { to: "/customer/agreement", label: "Data and security", icon: <Handshake /> },
] }]

/** The scan and consent pages come first because they need no sign-in. After that the kind of account decides the view. */
function App() {
  const { me } = useAuth()
  const path = useLocation().pathname
  // The page behind the QR code on a card: open to anyone, no sign-in
  if (path.startsWith("/scan/"))
    return <Routes><Route path="/scan/:ref" element={<ScanPage />} /></Routes>
  // The consent link from an e-mail or the desk: no sign-in either, since a guest has no account
  if (path === "/consent") return <ConsentPage />
  // Holders of API keys are not SISAL users, and have a sign-in of their own
  if (path === "/api-keys/sign-up") return <SignUpPage />
  if (path === "/api-keys/register") return <RegisterPage />
  if (path === "/api-keys") return <ApiKeysPage />
  if (!me) return <Loading />
  if (me.stage !== "full") return <LoginPage portal="public" />
  if (me.notice_due) return <NoticePage />
  const home = me.account?.kind === "customer" ? "/customer" : "/user"
  return (
    <Routes>
      {me.account?.kind === "user" && (
        <Route path="/user" element={<AppShell product="My access" groups={[...userNav, youGroup("/user")]} />}>
          <Route index element={<UserHome />} />
          <Route path="cards" element={<UserCards />} />
          <Route path="access" element={<UserAccess />} />
          <Route path="guests" element={<UserGuests />} />
          <Route path="activity" element={<UserActivity />} />
          <Route path="account" element={<SecurityPage />} />
          <Route path="agreements" element={<AgreementsPage />} />
          <Route path="about" element={<AboutPage />} />
        </Route>
      )}
      {me.account?.kind === "customer" && (
        <Route path="/customer" element={<AppShell product="Customer portal" groups={[...customerNav, youGroup("/customer")]} />}>
          <Route index element={<CustomerHome />} />
          <Route path="staff" element={<CustomerStaff />} />
          <Route path="orders" element={<CustomerOrders />} />
          <Route path="costs" element={<CustomerCosts />} />
          <Route path="agreement" element={<CustomerAgreement />} />
          <Route path="account" element={<SecurityPage />} />
          <Route path="agreements" element={<AgreementsPage />} />
          <Route path="about" element={<AboutPage />} />
        </Route>
      )}
      <Route path="*" element={<Navigate to={home} replace />} />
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
