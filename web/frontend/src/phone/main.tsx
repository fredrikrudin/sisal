/** Entry point of the host for phones (phone.html): one page, where an issuer approves a quick login. No admin code may be imported. */

import { StrictMode } from "react"
import { createRoot } from "react-dom/client"
import "@/index.css"
import { BrandingProvider } from "@/lib/branding"
import { QuickPhone } from "./approve"

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <BrandingProvider><QuickPhone /></BrandingProvider>
  </StrictMode>,
)
