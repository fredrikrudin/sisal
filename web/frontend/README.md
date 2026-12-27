# SISAL frontend

The pages for the four SISAL views, in React 19, TypeScript, Tailwind 4 and shadcn/ui, built with Vite. The server side and the rules are described in the [code guide](../docs/CODE_GUIDE.md).

## Commands

```bash
npm ci               # install exactly what package-lock.json says
npm run dev          # development server; sends /api to http://127.0.0.1:8000
npm run build        # type check and build to dist/
npm run lint         # oxlint
npm run test:pnr     # personnummer rules, same cases as the Python tests
npm run test:scanner # reading codes from a USB scanner, and the scanner test
npm run test:camera  # framing the picture for the card, and camera errors
npm run test:timetable # free times, breaks and days in the issuing schedule
```

For `npm run dev`, start the API with the port the browser sees, because the server checks where each request comes from:

```bash
cd web && SISAL_SCHEME=http SISAL_PORT=5173 uvicorn sisal_web.main:app --host 127.0.0.1 --port 8000
```

Then open http://localhost:5173 for the public site and http://admin.localhost:5173/admin.html for the admin site. Open addresses other than the first page through the menu: the development server does not know which of the two pages a deep link belongs to.

To see the built pages with sample data, build and start the demo server as described in [web/README.md](../README.md#run-the-demo).

## Four sites, four bundles

| Page | Entry point | Views |
|---|---|---|
| `index.html` | `src/public/main.tsx` | User and customer, and the scan page behind the QR code |
| `admin.html` | `src/admin/main.tsx` | Admin and settings |
| `site.html` | `src/site/main.tsx` | The [admin site of a site](../docs/SITE_ADMIN.md), on the server there |
| `phone.html` | `src/phone/main.tsx` | The page where an issuer approves a quick login on a phone |

Never import anything from `src/admin/` in `src/public/`, `src/phone/` or `src/site/`. That is what keeps admin code off the pages that need no client certificate, and off the site servers.

| Public site | Admin site |
|:---:|:---:|
| <img src="../docs/screenshots/02-user-home.png" alt="The user view on the public site" width="420"> | <img src="../docs/screenshots/11-admin-dashboard.png" alt="The overview on the admin site" width="420"> |

After a change that shows in a menu or on a page, retake the pictures in the READMEs with [`docs/take-screenshots.mjs`](../docs/take-screenshots.mjs). Its header says how. The quick login screen has [a script of its own](../docs/take-quick-login-screenshots.mjs), which also tests the whole flow in a browser.

## Folders

| Folder | Contents |
|---|---|
| `src/public/` | `user.tsx`, `guests.tsx` (the host's guests), `customer.tsx`, `scan.tsx`, `consent.tsx` (the page behind the consent link), `api-keys.tsx` (sign-up and own keys, for people without an account) |
| `src/admin/` | One file per area. `admin-pages.tsx` has the overview, people and approvals; `security-log.tsx` has the log; `settings-pages.tsx` has most of the settings; `guests.tsx`, `visit.tsx` and `guest-status.tsx` have the guests; `schedule.tsx` has the issuing schedule; `photo.tsx` has the picture for the card; `sites.tsx` has the choice of site, places and settings per site; `quick-login.tsx` has the quick login screen; `quick-screens.tsx` has its settings; `admin-rights.tsx` has who is an admin where; `offline-visits.tsx` has the review of visitor cards from sites that were offline; `backup.tsx` has backup and restore; `api-keys.tsx` has the API section |
| `src/phone/` | `approve.tsx`, the page that a phone opens after scanning a code on a quick login screen |
| `src/site/` | `pages.tsx` (overview, logs, staff), `cards.tsx` (check and stop a card), `visitors.tsx` (visitor cards), `words.ts` |
| `src/shared/` | Used by more than one site: sign-in and switching user, page frame, sign-in methods, My account, consent, the agreement of an organisation, what I have agreed to, About this system, the ID card, small building blocks |
| `src/lib/` | API calls, who is signed in, passkeys, branding, personnummer, USB scanners, cameras, the rows of the issuing schedule |
| `src/components/ui/` | Components from shadcn/ui. Their documentation is at ui.shadcn.com; keep local changes few, so they can be updated |
| `scripts/` | `check-pnr.mjs`, `check-scanner.mjs`, `check-camera.mjs` and `check-timetable.mjs`, run by `npm run test:pnr`, `test:scanner`, `test:camera` and `test:timetable` |

## How the pages work

- **Reading:** `useApi("/api/…")` gives `data`, `error`, `loading` and `reload`. With a second argument it sends that as a POST, for search words that must not be in the address. Call `reload()` after a change.
- **Changing:** `api.post("/api/…", body)`. It adds the CSRF token and throws an error whose message can be shown with `ErrorNote`.
- **Who is signed in:** `useAuth()`. The server decides the stage and the role, and the pages only follow.
- **Rights:** a hidden button is not protection. The server checks every call again.
- **The ID card** in `shared/id-card.tsx` follows an agreed design, and the same component is used for preview and print. Do not change its measurements without a new agreement.
- **No inline scripts or outside addresses:** the content security policy allows only our own files. Fonts are bundled.
