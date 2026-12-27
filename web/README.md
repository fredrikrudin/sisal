# SISAL web

This is the web front end for SISAL (Secure Identity System Authentication and Logon). It has four views on two separate sites:

| Site | View | For |
|---|---|---|
| `sisal.example.com` | **User** | Card holders: their cards (report one lost), their access, access requests, their own door log, their guests, and their passkeys and authenticator app |
| `sisal.example.com` | **Customer** | Partner companies: the agreement, their staff, orders and costs. They can register people and order access, but **never grant it** |
| `admin.sisal.example.com` | **Admin** | People search (by name or by exact personnummer), person details, showing a personnummer with a logged reason, blocks, approvals, **card printing**, the [issuing schedule](#issuing-schedule-option) and the log |
| `admin.sisal.example.com` | **Setup and settings** | Places and zones, doors (factors and offline limit), access groups, card designs, identity providers, admin rights (two-person confirmation), emergency-use review, sites and the security policy |

| User | Customer |
|:---:|:---:|
| ![A card holder's overview](docs/screenshots/02-user-home.png) | ![A partner company's overview](docs/screenshots/06-customer-home.png) |
| **Admin** | **Setup and settings** |
| ![The admin overview](docs/screenshots/11-admin-dashboard.png) | ![Places and zones](docs/screenshots/14-settings-places.png) |

Stack: **React + shadcn/ui** (Tailwind 4, Vite) → **nginx** → **FastAPI** on Uvicorn → **PostgreSQL** over TLS 1.3 with client certificates. Kong OSS can be added later for partner APIs ([a draft, not working yet](docs/INTEGRATIONS.md#from-outside-through-a-gateway)).

## Run the demo

```bash
pip install -r requirements-dev.txt
cd frontend && npm ci && npm run build && cd ..
mkdir -m 700 -p backups          # for Settings > Backup; leave SISAL_BACKUP_DIR out if you do not need it
SISAL_SCHEME=http SISAL_PORT=8000 SISAL_SERVE_STATIC=frontend/dist SISAL_BACKUP_DIR=backups \
  uvicorn sisal_web.main:app --host 127.0.0.1 --port 8000
```

Open http://localhost:8000 for the customer and user views, and http://admin.localhost:8000 for admin and settings. Chrome and Firefox resolve `*.localhost` by themselves.

### Or run it in a container

With Docker, nothing else needs to be installed:

```bash
docker compose -f compose.demo.yml up --build
```

The addresses and logins are the same. The container runs as an ordinary user with a read-only file system, and it is only reachable from your own computer. Keep it that way: the logins below are public, so never open the demo to a network or enter real people. This image is only for the demo. It is not the production setup.

GitHub Actions tests and builds the image for every change to the web app, but does not publish it. [LICENSE](../LICENSE) allows nobody to run SISAL without written permission. The image carries the license, the third-party notices and the license texts of the frontend packages in `/licenses`.

The demo keeps all data in memory, and it starts over each time the server restarts, unless you [start it from a backup](#on-a-new-server). Every sign-in needs a second factor. Add each TOTP secret below to an authenticator app.

| Account | Site | Password | TOTP secret | Enrolment code |
|---|---|---|---|---|
| `anna` (user) | public | `demo-anna-2026` | `A5ISCDH3YEBPJ7XSJB5OH6Q57RVGF3B6` | |
| `partner` (customer, Nordbygg AB) | public | `demo-partner-2026` | `2WDQRKUVREXN74TGXMPPHTDST7VT2KPN` | |
| `omar` (user, no second factor yet) | public | `demo-omar-2026` | | `0MAR5-N3WVS-R7KQ2-2026Q` |
| `adm-erik` (admin + settings) | admin | none | | `E7RK2-ADM1N-S3T9P-2026Q` |
| `adm-karin` (admin + settings, for what takes two admins) | admin | none | | `K4R1N-ADM1N-B7K2P-2026Q` |
| `adm-lisa` (admin only) | admin | none | | `B3RG4-ADM1N-K8W2R-2026Q` |
| `adm-maja` (admin + settings, Site South only) | admin | none | | `M4JA8-S0VTH-W3KQ2-2026Q` |
| `adm-sara` (issuer, Site North) | admin | none | | `S4RA7-GVARD-N7KQ2-2026Q` |
| `adm-nils` (issuer, Site North) | admin | none | | `N1RS6-GVARD-K2WQ7-2026Q` |
| `adm-elin` (issuer, Site North) | admin | none | | `E3RN5-GVARD-P8KQ2-2026Q` |
| `adm-amir` (issuer, Site North) | admin | none | | `AM1R7-GVARD-T4KQ9-2026Q` |
| `adm-tove` (issuer, Site North) | admin | none | | `T0VE2-GVARD-H6KQ3-2026Q` |
| `adm-karl` (issuer, Site North) | admin | none | | `KAR12-GVARD-W5KQ8-2026Q` |

Admins have no password. On the admin site, choose "Use your enrolment code", register a passkey, and sign in with it. Each code works once. Demo codes last 30 days; real codes last 30 minutes.

## The customer and user views

| A user's access and requests | A user's card | A company's staff |
|:---:|:---:|:---:|
| ![Access and requests](docs/screenshots/04-user-access.png) | ![Card preview](docs/screenshots/24-user-card-preview.png) | ![Staff of a partner company](docs/screenshots/07-customer-staff.png) |

A request, from a user or a company, waits under **Approvals** on the admin site until someone else decides:

![Approvals](docs/screenshots/13-admin-approvals.png)

## Registering a second factor (MFA enrolment)

A password alone can never add a sign-in method. Three rules close the usual gaps:

1. **The first factor, or a replacement for lost ones, needs an ID check in person.** At the service desk an admin checks a passport, national ID card or driving licence, then opens the person and chooses **Enrolment code** (or **Replace lost methods**). SISAL shows a one-time code once: 100 random bits, valid 30 minutes, for that account only. Only its hash is stored, and five wrong tries end it. Nobody can issue a code for themselves, and only an admin with the setup right can issue one for another admin. The issuer, the document type and the purpose are logged.
2. **The code can do one thing.** It opens a session that may only register one passkey (admins) or a passkey or authenticator app (users and customers). It cannot open any view. After registering, the person is signed out and signs in with the new method. A replacement removes every older passkey and app, and ends every session on the account, for example one on a stolen phone.
3. **Later changes need a fresh proof (step-up).** Adding or removing a passkey or the app needs a passkey or app code proven in the last 5 minutes. A stolen session cookie cannot add the thief's passkey. Removing a method signs the account out everywhere else.

Every change is shown to the account holder under **My account → Recent changes**, with who made it. The very first admin's code comes from the setup script on the server, which is the only issuer that is not a person (`issued_by = setup`).

| Enrolment code | Register | Replace lost methods | Step-up |
| --- | --- | --- | --- |
| ![](docs/screenshots/40-enrol-code.png) | ![](docs/screenshots/41-enrol-admin.png) | ![](docs/screenshots/44-code-issued.png) | ![](docs/screenshots/46-step-up.png) |

## Emergency account (break the glass)

For the day when no admin can sign in: lost passkeys, rights that have ended, or admins who have left. The first admin of every site with the setup right is asked about it at their first sign-in, and can say "Not now". It is always under **Settings > Emergency account**.

| At the first set-up | Register a pair |
|:---:|:---:|
| ![Set up an emergency account?](docs/screenshots/186-emergency-step.png) | ![Where each key will be kept](docs/screenshots/187-emergency-register.png) |

**Both security keys of a pair are needed together.** There is no password and no code. The private half of a key never leaves the key, and SISAL only stores the public half and where the key is kept.

```mermaid
sequenceDiagram
  participant A as Admin
  participant S as SISAL
  participant B as Another admin
  A->>S: Responsible person, two places, key A, key B
  S-->>B: The pair waits, at most 7 days
  B->>S: Confirm
  Note over A,B: The keys go to two places, with two people
  A->>S: Emergency: reason, first key and its PIN
  A->>S: The other key and its PIN, within 10 minutes
  S-->>B: The use waits for a review
```

### Setting it up

1. **Buy four security keys** (FIDO2, with a PIN), so two pairs. If one key is lost its pair is useless, and the other pair is the spare.
2. **Set a different PIN on each key**, with the maker's tool. Put each PIN in a sealed envelope, not in the same place as its key.
3. **Register both pairs** under Settings > Emergency account. Passkeys that are copied between devices, for example on a phone, are refused. The two keys of a pair must be kept in different places.
4. **Let another admin confirm** each pair. They should ask whoever registered it, face to face or by phone.
5. **Leave the keys** with different people, away from the server. Whoever needs the account must also reach the admin site: if it asks for a **client certificate**, keep a computer or smart card that has one.
6. **Test every key** with "Test a key", now and every 90 days. It signs nobody in.

Choose a responsible person who is not one of the everyday admins. The emergency account cannot give its own responsible person a new sign-in code, and that person can neither handle the keys nor review the use. While they are blocked the account does not work.

![Two key pairs in use](docs/screenshots/189-emergency-page.png)

### Using it

On the admin sign-in page, choose **Nobody can sign in? Use the emergency account**.

| The reason, and the first key | The second key |
|:---:|:---:|
| ![Reason and first key](docs/screenshots/190-emergency-sign-in.png) | ![The other key](docs/screenshots/191-emergency-second-key.png) |

Then help the ordinary admins back in, and sign out:

- **They have lost their passkeys:** open the person and choose **Replace lost methods**. They get an enrolment code, as always after an ID check.
- **Nobody is left:** give somebody a new admin right, with settings and for every site. It normally waits for a second person. Only when no such admin has a right that still counts does it start at once, and the log says so. After that, two people are needed again.

### Rules

- It works at every site and may change settings, for **one hour** at most. It cannot be left signed in with "Switch user".
- It **cannot change its own keys**, confirm a pair, or close itself, so one use leaves no way back in.
- Every use is in the security log with its reason, and stays under **Settings > Admin rights** and on the dashboard until someone other than the responsible person has reviewed it. SISAL cannot know who held the keys, so the person writes their user name in the reason. **Do not review a use that was your own.**
- Removing a pair and closing the account take one admin and count at once. The only pair in use cannot be removed.
- It has **no end date**. The installation check warns when there is no account, only one pair, or a key that has not been used for 90 days, and fails when the responsible person is blocked.
- **A restore** in the running system never changes the account or its keys. On a [new server from a backup](#on-a-new-server) the keys work as before, if the admin site has the same host name. A key only works for the host name it was registered at.

Rules in the app: `sisal_web/emergency.py`. Database: [`db/emergency_account.sql`](../db/emergency_account.md).

## Switching user, and quick login

Several people can be signed in in the same browser, for example at a desk. One of them uses it, and the others are **locked**.

1. **Switch user**, in the header of every page, locks the open session and shows who is signed in. The page is loaded again, so nothing of the first person's is left on the screen, also not in other tabs.
2. Whoever is next chooses their name and proves **their own** second factor: passkey, QR code or app code. Their session goes on, without a password. Somebody new signs in as usual and joins the list.
3. Nobody gets back in without a second factor, not even the person who just left.

| Who is signed in | Confirm it's you | One more is signed in |
|---|---|---|
| ![The list of signed-in users](docs/screenshots/146-switch-user.png) | ![Passkey, QR code or app code](docs/screenshots/147-switch-user-confirm.png) | ![Switch user in the header](docs/screenshots/148-more-signed-in.png) |

- **Sign out** ends the session of whoever uses the browser, and the others stay in the list. **Sign out everyone** ends all.
- **Time limits:** a locked session does not end from inactivity, but it always ends at the absolute limit, counted from the sign-in. When nobody uses the browser for as long as the inactivity limit, everybody in it is signed out.
- The public site and the admin site have a list each.
- Locking, unlocking and wrong tries are in the security log.

### Second factor by QR code

**Scan a QR code with your phone** is on the sign-in page, when switching user, when a method is confirmed again, and when a passkey is registered. The browser itself shows the code (the passkey standard's *hybrid* transport), and the phone approves with fingerprint, face or PIN. So it is as safe against false sign-in pages as every other passkey: the phone proves over Bluetooth that it is near, and the passkey only answers the real site.

- The phone needs a passkey for the site first: choose **Register on your phone with a QR code** when you use your enrolment code, or **On your phone, with a QR code** under My account.
- **Bluetooth and internet** must be on, on both the computer and the phone. The computer must reach `cable.ua5v.com` (Android) and `cable.auth.com` (iPhone), see [Microsoft's list](https://learn.microsoft.com/en-us/entra/identity/authentication/how-to-enable-authenticator-passkey).
- The button is a hint to the browser. Some browsers and Windows show their ordinary choice first, where the phone is one of the lines.

### Quick login screen for issuers

A computer at a desk can show up to **six issuers in a grid**, each with a QR code beside their name. The issuer scans their own code, approves on the phone, and the computer opens. **Switch user** on that computer leads to the same screen, where everyone who is signed in there has a green mark.

| Log in | Switch user |
|---|---|
| ![Six names with QR codes](docs/screenshots/150-quick-login.png) | ![Two of them are signed in](docs/screenshots/153-quick-login-switch.png) |
| **After the scan** | **On the phone** |
| ![Approve on your phone](docs/screenshots/152-quick-login-scanned.png) | <img src="docs/screenshots/151-quick-login-phone.png" alt="Approve on the phone" width="260"> |

The grid has three columns and two rows on an ordinary screen, and two columns on a narrow or upright one.

**Set it up** under **Settings > Quick login screens**, as an admin with the setup right at the site:

1. Add a screen: name, site, and one to six issuers in the order of the grid.
2. Sign in on the computer at the desk, open the same page there, and choose **Use this computer**.
3. Sign out. The computer shows the screen from now on, also after a restart.

![Settings for the quick login screens](docs/screenshots/149-quick-login-settings.png)

- **What the phone needs:** a passkey for the admin site, and the internal network or VPN. It needs no client certificate, see [below](#what-phones-can-reach). A phone that is not on the network can use **Other ways to sign in** and the browser's QR code: it then never opens the site.
- **Only issuers** can be on a screen, never full admins. Someone whose right ends or who is blocked disappears at once.
- **Only a connected computer** shows the names and gets codes. **Disconnect** it if it is moved or stolen. The connection signs nobody in.
- **A code** works once, for one person, on the screen that shows it. It is replaced every minute, and lasts at most 90 seconds, or two minutes after the scan. The passkey is the proof: the code alone opens nothing.
- **What it cannot do:** unlike the browser's own QR code, it does not prove that the phone is near the screen. Someone at the desk could send a picture of a code to an issuer and ask them to approve. The phone therefore shows which screen it is and says to approve only when standing in front of it. Tell the issuers.
- A screen that nobody uses signs everybody out after the inactivity limit, as usual.

#### What phones can reach

The admin host lets in only devices with a client certificate. The approval page therefore has **a host name of its own**, such as `phone.admin.sisal.example.com`, and the admin host stays as closed as before: in production SISAL does not start unless `SISAL_REQUIRE_ADMIN_CLIENT_CERT=1`.

```mermaid
flowchart LR
  phone["Phone on the internal network,<br/>no client certificate"] -- "scan, approve" --> p["phone.admin…<br/>only the approval page"]
  phone -. refused .-> a["admin…<br/>everything else"]
  pc["Computer with a<br/>client certificate"] --> a
  p --> app["SISAL"]
  a --> app
```

- **Only this is there:** the page `/quick`, its files, the company logo, and the two calls that read a code and approve it. Everything else answers 404, in nginx and once more in the app. Nobody can sign in there, and it gives no cookie.
- **The passkey is the same one**, since the name is under the admin host. An answer made on one of the two hosts does not count on the other.
- **Set it up:** a DNS name under the admin host, a server certificate from a CA that the phones trust, the last server in [`sisal.conf`](deploy/nginx/sisal.conf), and `SISAL_PHONE_HOST` in the [app's environment](deploy/postgresql.md). Open it only to the network that the phones use.
- **What it costs:** any device on that network can now reach this page. Without a code that is on a screen right now it learns only the company's name and logo. With one it learns the name of the issuer, the screen and the site.
- **Leave it closed** by not setting `SISAL_PHONE_HOST`: the phones then use the admin host, and each needs a client certificate.

Rules: `sisal_web/quick.py`, and [`db/quick_login.sql`](../db/quick_login.md) for the database. Demo: "Reception" at Site North has six issuers. Each needs a passkey first, with their enrolment code. A real phone cannot reach a demo on `localhost`, so this has been tested with a simulated phone, **not yet with a real one**. The same goes for the browser's QR code.

## ID card preview and printing

The card follows the agreed **SISAL ID card** design: portrait CR80 (53.98 × 85.60 mm), Barlow and Barlow Condensed (self-hosted, so the strict CSP stays), and three card types.

| Type | Band | Label under the name | Under the name |
| --- | --- | --- | --- |
| Employee | blue `#12407F` | EMPLOYEE | role |
| Contractor | rust `#A33B00` | CONTRACTOR | company |
| Visitor | grey `#3A3F45` | ESCORT ONLY | Visitor |

- **Front:** the company and site in the band, with the site code (NTH) on the right; a faded ghost photo with guilloche waves in the type's tint as a copy guard; the photo; "Valid to" day and year; the QR code; the name, the role or company, and the label; then "Access zones" with the card number and five fixed tiles.
- **Zone tiles A–E**, always in this order and colour (`card_zone` in `card_zones.sql`): A Common areas (yellow), B Offices (light blue), C Operations (green), D Technical (magenta), E Vehicles (purple). A zone the person does not hold shows a dash. A letter is printed only for zones the person can open at their site for at least 90 days. High security has no letter and is never printed.
- **Back:** how to check the card, how to wear it, the 24-hour number for a lost card, and where to send a found card. The company, check address, phone number and post box are issuer settings (`card_text`); the demo uses placeholders.
- **QR code:** a link to `https://<public host>/scan/<code>`. The code is 96 random bits (`qr_ref`, as `new_qr_ref()` in `card_scan.sql`), not the card number, so cards cannot be guessed. It is drawn as a single SVG path from the server, with no markup to inject.
- **Scan page (no sign-in):** green **Active** with the card number and the zones right now, or red **Not active** with a button to call security. Ended, blocked and unknown cards look the same, and the page never shows the name, the photo or the reason. Checks are rate limited and logged without the IP address.
- **Staff: show photo** opens the same card on the admin host (passkey sign-in), with the photo and the reason. That check is logged.
- **Preview:** admins see the front and back under Card printing and on each person. Users see their own cards under Cards, and cannot print them.
- **Steps, as in `issued_cards.sql`:** ordered → approved → printed → handed over (active). The person who ordered the card, and the person who gets it, cannot approve it. Nobody handles their own card. A blocked person, an order not yet approved, or a missing or unapproved [picture](#the-picture-on-the-card) stops the print.
- **Print:** the server first logs the print and freezes the layout, so the card says exactly what was recorded and can never be changed afterwards (`printed_enc`). The browser then prints the front and back as two portrait CR80 pages. Card printers such as Zebra, Evolis and HID Fargo take CR80 as the paper size; turn on duplex. A reprint, for example after a printer jam, is allowed until the hand-over and is logged with a count. An active card is never reprinted; issue a new card instead. See [docs/sample-card-print-CR80.pdf](docs/sample-card-print-CR80.pdf).
- **Hand-over** needs the holder's [consent](#consent-from-the-card-holder) and an ID check (passport, national ID card or driving licence). It activates the card and ends any older card of the same kind.

| Front, employee | Front, contractor | Back | Scan: active | Scan: not active |
| --- | --- | --- | --- | --- |
| ![](docs/screenshots/30-card-front-employee.png) | ![](docs/screenshots/31-card-front-contractor.png) | ![](docs/screenshots/32-card-back.png) | ![](docs/screenshots/25-scan-active.png) | ![](docs/screenshots/26-scan-not-active.png) |

### Stop a card

A card that is lost or stolen can be stopped at the desk without ordering a new one. Open the card from the person, a scan or **Card printing**, and choose **Stop card**. Issuers can do it at their own site, and admins at theirs.

- **A card in use** stops as *lost* or *stolen*, at every door at once. It cannot be started again: issue a new card if it turns up.
- **A card on its way** (ordered, approved or printed) shows **Cancel card** instead. If it was printed, destroy the plastic.
- **A [held card](#notes-security-reports-and-held-cards)** can be cancelled only by an admin who may release it. Otherwise an issuer could cancel it and order the same card again without the hold.
- **A guest** whose card is lost is still *On site* until the check-out.
- Nobody can stop their own card this way. The holder reports it under **Cards** on the public site.

Each stop is logged with who did it and the reason. A security report about the card stays open. The database has the same rules in `end_card()`.

![Stopping a card at the desk](docs/screenshots/134-stop-card.png)

## The picture on the card

The desk takes the picture with a **camera attached to the computer**, such as an ordinary USB webcam, or imports a file. Admins and issuers can do it, for people at their site.

| Step | What happens |
|---|---|
| 1. Take or import | A live picture with an oval for the face, and **Take picture**. Or **Import a file instead** (JPEG, PNG or WebP). With several cameras there is a list, and the computer remembers the choice |
| 2. OK? | The picture as it will be on the card. Drag it, or come closer. **OK, use it** stores it. **Take a new one** goes back. Nothing leaves the browser before OK |
| 3. Stored or new | The form for issuing or reissuing a card asks: **Use the stored picture**, with its date, or **Use a new picture** |
| 4. Approval | Whoever approves the card sees the stored and the new picture side by side, and approves both in one step, or rejects the picture |

| Take | OK? |
| --- | --- |
| ![Live picture with an oval for the face](docs/screenshots/118-take-picture.png) | ![Is the picture OK?](docs/screenshots/119-picture-ok.png) |
| **Stored or new, when reissuing** | **Approval** |
| ![The choice in the reissue form](docs/screenshots/120-reissue-picture.png) | ![Stored and new picture side by side](docs/screenshots/121-approve-picture.png) |

- **Nobody approves a picture they took**, and nobody takes their own. Otherwise one person at the desk could put a stranger's face on someone's card. This follows the setting *second approver for cards*: when it is off, a new picture is stored at once.
- The stored picture is used until the new one is approved. A picture can also be taken from the person's panel, without a card. Then it waits under **Card printing → New pictures**.
- A card on its way can get another picture until it is printed (**New picture for this card**). A printed card never changes.
- Someone without a stored picture needs one before the first card is ordered. **Guests have no picture.**
- **Stored:** a new JPEG of at most 600 × 800 pixels, encrypted. The time, place and other data in an imported file are dropped. SISAL does no face recognition.
- **Deleted:** a rejected picture at once. A replaced one, or one that was never approved, after 30 days, but never while a card with it is in use. The stored picture stays with the person.
- **Logged:** taken, imported, approved, rejected, deleted and looked at, with numbers and never names.
- The picture is taken before the holder answers about [consent](#consent-from-the-card-holder), which comes at the hand-over at the latest. Tell your data protection officer.

![New pictures that wait for approval](docs/screenshots/122-new-pictures.png)

### Setting up the camera

- **The page must use https.** Browsers allow no camera otherwise, except on `localhost`.
- The first time, the browser asks. Choose **Allow**. On managed computers, IT can allow it for the admin site in advance (`VideoCaptureAllowedUrls` in Chrome and Edge).
- Close Teams, Zoom and other programs that use the camera. SISAL says so if the camera is busy.
- Only the admin site may use a camera. The public site tells the browser to refuse it (`Permissions-Policy`). In nginx, the name of the admin site is in the `$sisal_camera` map in `sisal.conf`; change it together with `server_name`.
- At least 640 × 480 pixels works. Full HD is better.

This has been tested with simulated cameras in Chromium, **not yet with a real webcam**. Database: [`db/card_photo.sql`](../db/card_photo.md).

## Consent from the card holder

Everyone who is issued a card, guests and driver permits included, is asked to consent to two separate things. The answer is saved with the card: date and time, yes or no to each part, how it was given, the witness at the desk, and the exact text.

| Part | About |
|---|---|
| **Personal data (GDPR)** | What SISAL keeps, why, how long, and the person's rights |
| **Security vetting (säkerhetsskyddslagen, 2018:585)** | Register check and special personal investigation, if the work requires it. Chapter 3, section 18 allows these only with consent. The consent also covers later checks while the person takes part in the activity |

| How they are asked | Where |
|---|---|
| On the desk's screen | Card printing, open the card, **Show on this screen**. The admin is saved as the witness |
| On their own phone | **Answer on their phone** shows a QR code. No sign-in |
| By e-mail | **Send by e-mail**. The mail has the whole text and a link. A guest with an e-mail address gets it by itself when the card is ordered |
| By replying to the e-mail | An option, off from the start. See [Consent by replying to an e-mail](#consent-by-replying-to-an-e-mail-option) |
| In My SISAL | **Cards**, for people with a sign-in. The start page says when an answer is needed |

- **Admins choose what must be ticked**, with a switch for each part in Security policy. On, as from the start: no hand-over without a yes. Off: the text is still shown, but the tick is optional. The form says which it is.
- **The part about personal data is also optional** for people whose [organisation has an agreement](#agreement-for-a-whole-organisation).
- **The answer is saved as it was given.** An optional part without a tick is saved as *not ticked*: never as a yes, and not as a refusal. When nothing must be ticked, the holder can press **I have read this**, and the card is handed over once they have been shown or sent the text.
- Nothing is ticked in advance, and each part has its own box.
- **Withdraw** in the same place as the answer was given: the link works until the card ends. The card does not stop by itself. It shows on the security dashboard under *Consent withdrawn or refused*, and an admin decides.
- Cards handed over before this was added have no answer, and keep working.
- An address typed at the desk is used once and not saved.
- **Whoever has the link can answer**, also the admin who made it or chose the address. SISAL therefore keeps who made each link, and writes to the security log when it is opened by a browser that is signed in as somebody else, or from the same network address as that admin. The desk sees a text about it by the answer. The address is a sign and no proof, since the holder may be on the same network, so the answer still counts. An admin on another network is not noticed: the strongest answer is the one given at the desk with a witness.

> **Before real use:** the texts, in Swedish and English in `sisal_web/consent.py`, are a draft. Have a lawyer or your data protection officer approve them. Consent is often a weak ground under the GDPR between employer and employee, because it is hard to call it voluntary, above all when the card depends on it. They may advise another legal ground, with this text as information. Then turn off the GDPR switch: the text is still shown.

| Consent page, on a phone | At hand-over | In My SISAL |
|---|---|---|
| ![](docs/screenshots/100-consent-page.png) | ![](docs/screenshots/101-consent-at-hand-over.png) | ![](docs/screenshots/102-consent-my-sisal.png) |

| An optional part at the desk | Saved as not ticked | What must be ticked |
|---|---|---|
| ![The part about personal data says that it is optional](docs/screenshots/143-consent-optional.png) | ![The card says that personal data was not ticked](docs/screenshots/144-consent-not-ticked.png) | ![Two switches in Security policy](docs/screenshots/145-policy-what-must-be-ticked.png) |

### Agreement for a whole organisation

A company accepts one agreement on personal data (GDPR) and security (NIS2) for all its people. It follows them: everyone who belongs to the company is covered, also those added later, and nobody who has left.

| | Partner company | Own company |
|---|---|---|
| Who accepts | Its own account in the customer portal, under **Data and security**. Or an admin enters what was signed on paper, with a reference to it | An admin, for a named representative |
| Where admins see it | **Settings > Organisation agreements**, only for admins of every site | The same page |

- **What it changes:** the card does not wait for the tick about personal data. The holder is still shown the text, and their own answer is saved with the card.
- **What it does not change:** security vetting (säkerhetsskyddslagen) is always each person's own answer. Guests belong to no organisation, so they answer for themselves.
- **It is not a consent from the employees.** An employer cannot consent under the GDPR for somebody else. The company confirms its own duties: a legal basis, correct data, that its people have been informed, and that incidents are reported.
- **Either side can end it.** Cards in use go on, and new ones wait for the holder's own consent again, if the policy asks for it.
- **A new text** (`VERSION` in `sisal_web/orgterms.py`) asks the company again. The old agreement counts until then.
- Every entry is kept with the date, the exact text, who entered it, and the representative's name (encrypted) and title. The card keeps which agreement applied when it was handed over.
- Everyone sees their organisation's agreement under **What I have agreed to**, without who signed it.

> **Before real use:** the text is a draft. Have a lawyer or your data protection officer approve it, and decide whether you also need a data processing agreement (article 28).

| A partner reads and accepts | Accepted | All organisations, in Settings |
|---|---|---|
| ![The agreement with the form](docs/screenshots/140-organisation-agreement.png) | ![The accepted agreement and its history](docs/screenshots/141-organisation-agreement-accepted.png) | ![Own company and partners with status](docs/screenshots/142-settings-organisation-agreements.png) |

Rules: `sisal_web/orgterms.py`, and [`db/org_agreement.sql`](../db/org_agreement.md) for the database.

### Consent by replying to an e-mail (option)

Turn it on under **Settings > Consent by e-mail**. The consent mail then says that the holder can also answer by replying, with the exact sentences to write. In most mail programs a click on a choice opens a reply that is already written. The link in the mail works as before.

| The holder writes | Saved as |
|---|---|
| *I consent to my personal data being processed* | Yes to personal data (GDPR) |
| *I consent to a register check and a special personal investigation* | Yes to security vetting (säkerhetsskyddslagen) |
| Both lines | Yes to both. A part that is not mentioned is a no |
| *I do not consent*, or *I withdraw my consent* | No to both, or a withdrawal |

The same sentences exist in Swedish. They are in `sisal_web/replies.py`.

- **No personal data in the mail:** no name, no card number, and SISAL's answer does not repeat what the holder said.
- **Proof of who answers:** the subject has a random reference that works only for that card, and only from the address the mail was sent to. The address is kept only as a keyed hash, until the card ends. A sender address alone is easy to fake, so it is never enough. Someone who can read the holder's mail can still answer for them, as with the link.
- **A yes counts once**, for 14 days (1 to 60 can be chosen). If the card has had another answer since, an old mail cannot turn it into a yes. A no counts until the card ends.
- **Never a consent:** an unclear reply, extra conditions, the quoted mail, an out-of-office reply. For an unclear reply the holder gets a mail with the link, at most twice for each consent mail, and the desk sees it on the card.
- **A reply from another address** than the mail was sent to never counts, even with the right reference. The desk sees on the card that one has come, and it is logged with the card number but without the address. SISAL does not answer it.
- **What is kept:** date, yes or no, language and the text of the mail. The reply itself is deleted from the mailbox when it has been read.

**The mailbox:** an address of its own, read with IMAP over TLS every two minutes, for the whole installation. Use it for nothing else. SISAL touches only mail with a reference in the subject. Mail that it cannot handle is flagged and left. **Test the saved mailbox** signs in and counts, and changes nothing. A server that keeps its own copies of deleted mail, such as a backup, needs a time limit there too.

> **Microsoft 365 does not work yet.** It accepts only OAuth for IMAP, not a password. The option needs a server that accepts a password over TLS.

SMS is not built. It would need a provider and a way in for answers. The references have a channel, and `read_answer()` does not depend on e-mail, so both can be reused.

| Settings | The mail |
|---|---|
| ![](docs/screenshots/123-consent-mail-settings.png) | ![](docs/screenshots/124-consent-mail.png) |

## First sign-in, My account and what I have agreed to

Every user, partner and admin reads one page before their first page in SISAL. It says that use is logged, why and for how long (NIS2, cybersäkerhetslagen 2025:1506), what is kept about the account (GDPR), and what security vetting means (säkerhetsskyddslagen). They confirm that they have read it, and the date and exact text are saved with the account. This is information, not a consent. It is asked again when the text or the time changes. The number of months comes from the setting `log_retention_months`, see [Security log](#security-log-nis2).

Then the menu has the group **You and SISAL** on both sites:

| Page | Contents |
|---|---|
| **My account** | Change password, passkeys, authenticator app, and recent changes to them. Admins have no password, so they only see their passkeys |
| **What I have agreed to** | Every consent and confirmation of their own, with date and the text they saw, and the agreement of their organisation |
| **About this system** | What SISAL does, for the people who use it. Text in `frontend/src/shared/about.tsx`: write only about what is built |

A new password needs the current one, a factor proven in the last 5 minutes, and at least 12 characters. It ends all other sessions, and wrong tries count towards the lock.

| First sign-in | About this system |
|---|---|
| ![](docs/screenshots/103-first-sign-in.png) | ![](docs/screenshots/104-about.png) |

| My account | What I have agreed to |
|---|---|
| ![](docs/screenshots/105-my-account.png) | ![](docs/screenshots/106-agreed-to.png) |

## Sites

One installation serves several sites. An admin works with **every site**, or only with the sites their right names. Everything follows that: people, cards, approvals, guests, reports, dashboards, the log and the settings. The server checks it on every call, and [`db/sites.sql`](../db/sites.md) has the same rules for the database.

| Who decides | |
|---|---|
| **The person's home site** | Cards, pictures, personnummer, enrolment codes, and a block everywhere |
| **The site of the place** | Access there, also for people from other sites. Its admins see the name and the access a visitor has there, and can shut them out of their own site |
| **Admins of every site** | Access to the whole organisation, shared zones, new sites, and the default settings |

- **Choice of site:** an admin with more than one site chooses one, or all of them, at the top of the page.
- **Admin rights** (Settings): choose person, role, sites, and an end date within a year. A second person must confirm a new or wider right. A narrower one counts at once. Nobody handles their own right or gives more than they have, so an admin of a site can only make admins of that site.
- **Settings per site** (Settings > Security policy): second approver, what issuers and hosts may do, scanning of guests, the issuing schedule, the longest visit and the zones an issuer may give. Each one follows the default until the site has its own. **An admin of a site can only make a rule stricter**; an admin of every site can also allow more. Turning off a second approver takes [two admins](#issuer-role-guard-or-helpdesk).
- **Places and zones:** a site can have zones of its own next to the shared ones. The letter on the card means the same at every site.
- **The same for every site:** sign-in, sessions, log retention, consent, organisation agreements and the mailbox for replies, company name and logo, directories and database.
- **Systems and partners:** an API key and a partner agreement can be limited to some sites.

Demo: sign in as `adm-maja` for Site South, and as `adm-erik` for every site.

| Choice of site | An admin of one site |
|---|---|
| ![Choice of site](docs/screenshots/131-site-choice.png) | ![Overview for Site South only](docs/screenshots/132-site-admin.png) |

| Give an admin right | Settings for one site |
|---|---|
| ![Give an admin right](docs/screenshots/128-give-admin-right.png) | ![Security policy for one site](docs/screenshots/129-site-policy.png) |

| A zone for one site | A visitor from another site |
|---|---|
| ![Add a zone](docs/screenshots/130-add-zone.png) | ![Only the access at this site is shown](docs/screenshots/133-visitor-from-another-site.png) |

### Attach a site server

Each site has a server of its own, so that its doors work when the connection is down. **Settings > Sites > Attach a server** leads through it, for admins of every site:

1. **Site and name.** Choose the site and name its server.
2. **Set up the server.** Download a script that is filled in for this server, run it there, and type the one-time code.
3. **Checks.** SISAL decides ten checks from what the server answers.
4. **Right server?** Type the number that the person at the server reads out.
5. **Approval and first sync.** Another admin approves, and SISAL compares what the server has with what it sent.

| The script and the code | The checks |
|---|---|
| ![The script, its checksum and the one-time code](docs/screenshots/201-attach-script.png) | ![Ten checks, and the field for the number of the server](docs/screenshots/202-attach-checks.png) |
| **Another admin approves** | **Attached** |
| ![What the server gets, and the Approve button](docs/screenshots/205-attach-approve.png) | ![Doors, rights and cards at the site](docs/screenshots/206-attached.png) |

In the demo, **Site East** has no server yet. **Pretend to be the server** plays it, or run the script on a Linux computer that also runs the demo. Then sign in as `adm-karin` to approve.

[Site servers](docs/SITE_SERVER.md) has the whole guide: options of the script, set-up by hand, and what is not built yet.

### When a site loses contact

Each site has a server of its own that calls SISAL every ten seconds. Without contact its doors go on working with the latest signed package, but only for a limited time. **Site servers** in the menu shows how each site is doing.

| | |
|---|---|
| **The doors** | Each works until its offline limit, counted from when SISAL made the latest package: 24 hours, or 1 hour for high security (Settings > Doors). Then it stays locked for every card until the site is back |
| **A stopped card** | The site cannot know that it is stopped, so **it can go on opening doors there until the offline limit at most**. SISAL says at once which doors and until when. Call the site: the guard stops the card there, and you note that it is done |
| **The alarm** | No contact for 15 minutes, for 4 hours, or a stopped card that can still open doors: a failed entry in the [security log](#security-log-nis2) and so on the log server, once each. By e-mail too, if you [turn that on](#alarm-by-e-mail-option) |
| **A planned outage** | Up to 72 hours without the alarm about the site. Doors and stopped cards are as always |
| **Back again** | The site gets one package with everything as it is now, never old changes one by one. Until then it tries after 10, 20, 40, 80 and then every 120 seconds |
| **Gone for more than 30 days** | The server gets nothing until an admin of every site lets it in, since it can have been moved, copied or stolen |
| **Stops at the site** | What the guard stops there counts only there. SISAL shows it, and an admin decides about the card |

If somebody turns back the clock of a site server to keep old access alive, every door there answers `clock_wrong` and stays locked.

| A site without contact | Where the card is stopped |
|---|---|
| ![Site servers](docs/screenshots/215-site-offline.png) | ![The card can still open doors](docs/screenshots/216-stopped-card-still-open.png) |

| The overview | Back again |
|---|---|
| ![Warning on the overview](docs/screenshots/217-overview-site-offline.png) | ![Site servers, all in contact](docs/screenshots/218-site-back.png) |

Demo: Site South starts without contact. Stop Omar Haddad's card, and look under **Site servers**, where you can also put the cable back. The demo's site servers are pretend ones inside the web app. The real program, `tools/sisal_site.py`, follows the same rules with a real PostgreSQL. Rules: `sisal_web/site_offline.py`, and for the databases [`site_offline.sql`](../db/site_offline.md) and [`site_offline_local.sql`](../db/site_offline_local.md).

#### Alarm by e-mail (option)

**Settings > Site alarm by e-mail** sends a mail when a site is lost. It is off until an admin writes who gets it and turns it on.

| Setting | |
|---|---|
| **Alarm about** | *Every site*, for admins of every site. Each site can also have a list of its own, set by the site's admins. It is in addition to the first one, so a site's admin cannot turn off the alarm for the others |
| **Send to** | At most 10 addresses. Stored encrypted, and never in a log |
| **When** | After 15 minutes and again after 4 hours, or only after 4 hours. Always when a site calls but does not get up to date, or waits to be let in |
| **Also** | Stopped cards that can still open doors, and when the site is back. Both can be turned off |

- Several things at the same time become one mail. It names no person and no card.
- A planned outage sends no mail about the site.
- The default mail server is tried first and then the site's own, since a mail server at a lost site is often lost too.
- A mail that fails is tried again after 1, 5, 15 and 60 minutes. Then the security log says that the alarm could not be sent. Every try is under **Settings > Sent e-mail**, and **Settings > Installation check** fails if the alarm is on without a mail server.
- SISAL cannot send anything when it is down itself. Let another system watch `/api/health`.

| The setting | The mail |
|---|---|
| ![Who gets the alarm, and when](docs/screenshots/244-site-alarm.png) | ![The alarm as a mail](docs/screenshots/245-site-alarm-mail.png) |

Rules: `sisal_web/site_alarm.py`, and for the database [`site_alarm.sql`](../db/site_alarm.md).

### The site's own admin site, and visitor cards

Each site can have its own small admin site, on the server at the site. It works when central SISAL cannot be reached. Staff there see when the doors stop, check a card, and stop it at that site. While the site is offline, two of them can also let a visitor into common areas for up to 12 hours with a card that was prepared in advance. They cannot give any other access.

| The site is offline | The visitor's card, at the site |
|---|---|
| ![The overview at the site](docs/screenshots/232-site-offline.png) | ![A visitor card that is out](docs/screenshots/239-site-visitor-here.png) |

Afterwards an admin reviews each visit in central, under **Offline visits**. That is also where the blank cards are added:

![Offline visits](docs/screenshots/242-offline-visits.png)

[The admin site of a site](docs/SITE_ADMIN.md) has the whole guide: every page, who may do what, how to try it and how to install it. Rules: `sisal_web/site_visits.py`, and for the databases [`site_admin.sql`](../db/site_admin.md), [`site_visitors.sql`](../db/site_visitors.md) and [`site_staff.sql`](../db/site_staff.md).

## Issuer role (guard or helpdesk)

An **issuer** is an admin account with a narrower role, for a guard or the helpdesk at one site. It signs in with a passkey like every admin.

| An issuer can | An issuer cannot |
| --- | --- |
| Find people at their own site, and see their cards and access | Create a person, other than a guest |
| Issue a first card, and reissue one that is lost, stolen, damaged or due for renewal | See a personnummer, block anyone, or read the log |
| Approve, print, hand over and [stop](#stop-a-card) cards, with an ID check at hand-over | Give any zone other than public areas and parking |
| Give access to **public areas and parking** at their site, for 1 to 365 days | Handle their own card or access, or use the settings |

- **Reissue:** a lost or stolen card stops at every door the moment the new one is ordered. A damaged or renewed card keeps working until the new card is handed over. Only one card can be on its way at a time.
- **Stop card:** a card can also be stopped without a new one, see [Stop a card](#stop-a-card).
- **Second approver, a setting** under **Security policy → Second approver**. Both switches are on by default, and a site can have [its own settings](#sites):
  - *Card orders and reissues:* when on, someone else must approve the order before it can be printed. When off, the issuer's order is ready to print at once.
  - *Access given by an issuer:* when on, the issuer's grant waits under **Approvals** until another issuer at the same site, or an admin, approves it. When off, it applies at once.
  - **Turning one off takes two admins.** The other settings are saved at once, but this one waits at the top of the page until another admin with the setup right confirms it, within 7 days. Until then a second person is still needed. The same goes for one site. Turning it on counts at once. With a single admin of every site, it therefore cannot be turned off for everyone.
  - Whatever the setting, nobody ever approves their own card or access, or a request they made.
- The demo issuer is `adm-sara` (Sara Lund, guard at Site North). Enrolment code: `S4RA7-GVARD-N7KQ2-2026Q`.
- In the database: [`db/issuer_role.sql`](../db/issuer_role.sql) adds the `issuer` role with its rights, zone limits per role (`data_role_zone`), the two settings (`approval_policy`), requests that wait for a second person (`limited_access_request`), and an `approve_card()` that follows the setting. Row-level security on `access_right` checks the zone limits too.

| Issuer's view of a person | Reissue a lost card | Give parking | A question to turn off a second approver |
| --- | --- | --- | --- |
| ![](docs/screenshots/61-issuer-person.png) | ![](docs/screenshots/62-reissue-lost.png) | ![](docs/screenshots/63-give-access.png) | ![](docs/screenshots/66-policy-second-approver.png) |

## Card verification API

> **All fields, answers, errors and limits are in [docs/API.md](docs/API.md).** How to connect a door system, a barrier, a training system or a mail server is in [docs/INTEGRATIONS.md](docs/INTEGRATIONS.md).

There are two ways to check a card:

- **People** scan the QR code with a phone. That opens the public scan page (`/scan/<code>`), described above. No key or sign-in is needed.
- **Systems** call the verification API. This covers door controllers, reception tablets and partner gates. Each system has its own key, with its own rights and sites. See [API keys and invitations](#api-keys-and-invitations).

```
POST /api/verify/v1/card
Authorization: Bearer svk_...
Content-Type: application/json

{"qr": "1B19D8CF02F004561AEA4A43"}            # the code from the QR, or
{"credential": "<uuid read from the NFC chip>"}  # the credential's public reference
{"qr": "...", "door": 2}                         # also: may this card open door 2 now?
```

```json
{"active": true, "card_no": "3HV8-PT6W", "checked_at": "...", "valid_to": "...", "site": "Site North",
 "zones": [{"mark": "A", "held": true, ...}, ...],
 "door": {"id": 2, "name": "Server room 102", "allowed": true, "factors_needed": 2}}
```

- The answer never contains the name, photo or personnummer. Ended, blocked, expired and unknown cards all get the same answer with `"active": false`. Only a key with the right **See the reason** also gets `result`, using the values of `card_result()` in `issued_cards.sql` (`ok`, `blocked`, `expired`, `lost`, `replaced`, `clearance` for a driver permit whose clearance has ended, `not_handed_over`, `unknown`).
- The printed card number is never accepted as input, because it is easy to guess.
- `factors_needed` tells the door whether it must also ask for the PIN. The door's own offline rules still apply. This API is for online checks and does not replace the site node.
- Every check is logged with the system's name. Each key may make 600 checks a minute. Wrong keys are limited per IP address.
- Keep this API on the internal network (the admin host) or behind [a gateway](docs/INTEGRATIONS.md#from-outside-through-a-gateway). nginx answers 404 for it on the public host. Never expose it on the open public site without a gateway.
- A key can be limited to some sites. It then knows only the doors, guests and people of those sites. Whether a card is active is the same everywhere, except that someone who is blocked at all of the key's sites gets `"active": false`.
- Demo key (demo only): `svk_demo-reception-tablet-2026`, which also sees why a card is not active, and works for Site North.

### API keys and invitations

Everything about keys is in one place on the admin site: **Setup and settings > API**. It needs the setup right, and an admin of some sites sees and changes only what belongs to them.

![The API overview: keys, invitations, access rights and sites](docs/screenshots/266-api-overview.png)

| Page | For |
|---|---|
| **API overview** | How many keys work, which end soon, who asks for access, and what the keys may do at each site. Open or close the registration |
| **API keys** | Add, change, reissue and revoke |
| **Invitations** | Invite somebody outside, send again, withdraw |
| **Key holders** | Who has signed up. Decide what their own keys may do, send a link for a new passkey, or remove the person and all their keys |

**Access rights.** Every key can ask [if a card is active](docs/API.md#is-this-card-active), and gets only yes or no. Besides that, it can do only what is ticked: check cards, see why a card is not active, clear people for driver permits, look up guests' cars, or read guests. [What each one gives](docs/API.md#keys-and-rights).

**Sites.** Every site, or one or more. Only an admin of every site can give a key for every site. Rights, sites and the last day can be changed later, and count at the next call.

| Change rights and sites | All keys |
|:---:|:---:|
| ![Changing the rights, sites and last day of a key](docs/screenshots/267-api-change.png) | ![API keys](docs/screenshots/56-verify-clients.png) |

**Inviting somebody** gives them one key, with exactly the access that the admin chooses.

1. The admin chooses the rights, the sites and how long the key lasts (1 to 730 days, usually 365), and types who it is for.
2. SISAL mails a link that works once, for 7 days. Without a mail server the admin sees the link once, to hand over in another way.
3. The person opens the link, registers a passkey, and sees the key once. The admin never sees it.
4. On `https://<public host>/api-keys` they can later sign in, see their keys, get a new one or revoke.

| Invite | Sign up | My API keys | Get a new key |
|:---:|:---:|:---:|:---:|
| ![Inviting somebody to a key](docs/screenshots/260-api-invite.png) | ![The sign-up page](docs/screenshots/262-api-sign-up.png) | ![The holder's own keys](docs/screenshots/264-api-my-keys.png) | ![Reissuing a key](docs/screenshots/263-api-reissue.png) |

- **A new key** has the same rights, sites and last day. The holder chooses whether the old one stops at once, after 24 hours or after 7 days, and must have used the passkey in the last five minutes.
- **The holder cannot** change rights, sites or the last day, and is not a user of SISAL.
- **An invitation stops** if the admin who sent it loses the right to. Another admin can send it again.
- **A lost passkey:** the admin sends a link that lasts 24 hours and replaces the older passkeys. The keys go on working. Call the person on a number you already know first: whoever has the link gets their keys.
- **Personal data:** name and address are encrypted, and the log has only a number. They are deleted 90 days after the last key has ended, or at once with **Remove**. Invitations are deleted after 30 days.
- A restore from a backup never brings back a revoked key, an old key or a removed person.

| Invitations | Key holders |
|:---:|:---:|
| ![Invitations](docs/screenshots/265-api-invitations.png) | ![People with API keys](docs/screenshots/268-api-holders.png) |

### Registering without an invitation

Anyone can get a key that only answers **is this card active, yes or no**:

1. On `https://<public host>/api-keys`, choose **Register**, and write a name, a company and an e-mail address.
2. Open the link in the mail. It works once, for 24 hours. Then register a passkey, which is used instead of a password.
3. On **My API keys**, choose **New key**, copy it, and put it in the system. Revoke it on the same page.

| Register | Make a key | My API keys |
|:---:|:---:|:---:|
| ![The registration page](docs/screenshots/269-api-register.png) | ![A new key, shown once](docs/screenshots/270-api-new-key.png) | ![My API keys, with how to use them](docs/screenshots/271-api-my-page.png) |

**More than yes or no:** the person chooses **Ask for more** and writes why. An admin sees it on the API overview and the security dashboard, and answers under **Key holders** with rights, sites and a last day. It counts at once for every key that the person has made, and the person gets a mail. An admin of one site can give access there only.

| Asking | Answering |
|:---:|:---:|
| ![Asking for more access](docs/screenshots/272-api-ask.png) | ![The admin decides](docs/screenshots/273-api-access.png) |

- **SISAL checks the address, not who the person is.** Call the company on a number you already know before you give access.
- A key lasts a year, and a person can have 10. An admin can revoke any of them, or remove the person.
- **Closing the registration:** an admin of every site does it on the API overview. Keys that exist go on working.
- The registration needs the default mail server (Settings > E-mail). In the demo without one, the link is shown on the page.
- The page gives the same answer whether an address has an account or not, and sends at most one mail in ten minutes to each address.

Code: `sisal_web/api_keys.py` and `views/api_keys.py`. Database: [`db/api_keys.sql`](../db/api_keys.md) and [`db/api_key_accounts.sql`](../db/api_key_accounts.md). The pictures are made by `docs/take-api-key-screenshots.mjs`, which also tests the whole way in a browser.

### Card types an issuer can issue

- **Standard card**, valid 2 years. It is the employee or contractor card, chosen from the person. A contractor card never runs past the partner agreement.
- **Temporary card**, valid 1 to 365 days, chosen when the card is issued. The design follows Pezon's direction: the agreed card with a teal band (#006D77), and a red matrix of "TEMPORARY · ENDS <date>" laid diagonally over the whole front, including the photo and name, so it cannot be cut away. The end date and the label are red too. The QR code sits above the matrix so it always scans.
- Access given by an issuer never outlasts the person's card. A longer request is shortened to the card's end, also when it is approved later, and an issuer cannot give access to someone without a card.

![Issuing a temporary card](docs/screenshots/70-issue-temporary.png)
![Temporary card](docs/screenshots/73-temporary-card-matrix.png)

### Enrolment codes from issuers (setting)

Settings > Security policy > "Issuers may issue enrolment codes for users", **off by default**. When it is on, an issuer can check an ID document and hand out an enrolment code (first factor or replace lost factors) for user accounts at their own site. It is never allowed for admin accounts, for people at another site, or for the issuer themselves.

![Issuer handing out an enrolment code](docs/screenshots/74-issuer-enrolment.png)

### Notes, security reports and held cards

When an issuer orders or reissues a card, there are three more fields:

- **Notes:** free text, seen only by staff, never by the person and never printed.
- **Report security:** tick it if something was suspicious at the desk. Full admins get a report under Administration > Security reports, with the note, the person, the card and the issuer. The overview shows how many are open. The admin closes a report with what was done. The issuer who raised it cannot close it.
- **Hold card until approval:** the card cannot be printed or handed over until a full admin, not an issuer and not the one who held it, approves it under Card printing. This holds even when the second-approver setting is off.

A report or a hold needs a note of at least 10 characters. Database: `db/security_reports.sql`.

![Report security and hold, at the desk](docs/screenshots/81-issuer-report-hold.png)
![Security reports for admins](docs/screenshots/82-security-reports.png)

### Checking who is at the desk

Before an issuer (or admin) issues a card or an enrolment code, the dialog shows **Check who this is**: the person's current card as printed (or the last ended one), or the photo on file when there is no card, and the facts SISAL holds: name, personnummer masked as `YYYYMMDD-X**X`, company or title, home site, card numbers, sign-in name and zones. The masking happens on the server, so the full personnummer never reaches the issuer's browser. Every look is written to the log. The same view is under "Check who this is" in the person panel.

![Check who this is, when reissuing](docs/screenshots/75-identity-check-reissue.png)

## Issuing schedule (option)

For days when many people get their card. An admin sets the hours, and the staff at the desk place each person by hand. **Nobody has to use it**: a card can always be issued without a time.

| Who | What |
|---|---|
| **Admins** of the site | Make the schedule under **Issuing schedule**: a day, a week or up to 31 days, opening and closing time, breaks and lunch, and the usual time for each person (5, 10 or 15 minutes). A day can be closed, for example a holiday |
| **Staff**, issuers and admins | Choose a free time and who comes. People with a card on the way and no time are listed first. Another length can be chosen for each person. Move, remove or tick off |
| **The card holder** | Sees the time and the place on their own start page |

- **Print** gives the timetable on A4, one page for each day.
- **Invitation:** only when the desk asks for it. The desk writes the address, and the person gets the time in Swedish and English with a calendar entry, but without their name. If the time is moved, the desk sees "Has the old time" until the new one is sent. If it is removed, the person gets a cancellation. At most 5 mails per booking.
- **Hours cannot be changed so that a booked time falls outside.** Move or remove those people first.
- Handing over the card ticks the time off.
- A person has one coming time, at their home site. Guests and blocked people cannot be placed. For another desk, or a day with other hours, make one more schedule.
- **Weeks** start on Monday and have the Swedish numbers: week 1 is the first with at least four days in the new year. An admin can choose a whole week by its number. An admin of every site can let the week start on Saturday or Sunday instead, under Security policy → Issuing schedule, and the numbers follow. The small calendar that opens in a date field belongs to the browser, and follows its language.
- **Setting:** Security policy → Issuing schedule, on from the start. A site can turn it off for itself.
- Schedules, with the times and addresses in them, are deleted 30 days after the last day.

Rules: `sisal_web/schedule.py`, and [`db/issuing_schedule.sql`](../db/issuing_schedule.md) for the database. Demo: `adm-sara` has the schedule "New cards", and Sami Laine has a card on the way but no time.

| An admin sets the hours | The day at the desk |
|---|---|
| ![New schedule](docs/screenshots/135-schedule-hours.png) | ![A day in the schedule](docs/screenshots/136-schedule-day.png) |

| Place a person | The week |
|---|---|
| ![Place a person](docs/screenshots/137-schedule-place.png) | ![The week](docs/screenshots/138-schedule-week.png) |

## Driver permits

A driver permit is **its own card**, next to the ID card. It follows the agreed card layout, but the access zone area shows the **levels given** (up to five), each with the symbol of a vehicle, and the back lists what each level means. It opens no doors, and a door check with it always says no. The design (yellow band, DRIVER PERMIT label) is a **proposal**.

- **Levels per site or company:** Settings > Driver permits. The sample levels (truck and loader classes) are **examples**, marked as such, until the real ones are set.
- **Vehicle symbols:** each level can have one of twelve: car, van, lorry, bus, tractor, forklift truck, pallet truck, wheel loader, excavator, mobile crane, telehandler or lift platform. Choose it in the same place. The symbol is on the front, on the back and on the page that a scan opens. Two levels can share a symbol, and a level without one shows a larger letter. A card that is already issued keeps what is printed on it. The symbols are drawn for SISAL in `frontend/src/shared/vehicles.tsx`, which says where a new one must be added.
- With four or five levels the back is set tighter, and a level name longer than about 25 characters is cut there.
- **Who issues:** an admin can issue any level. An **issuer** (own site only) can issue a level only when the person is **cleared** for it. An admin clears a person in the driver permit dialog, or another system, such as a training system, clears them through the API.
- A driver permit is never valid longer than the person's ID card, and the person must have one.
- **A permit ends with the clearance.** It is not valid longer than the clearances for its levels. When a clearance is taken away, by an admin or by the training system, the whole permit stops at once, because the level is printed on it. A level that an admin gave without a clearance has none that can end. A renewed clearance never extends a permit: issue a new one.

```
POST /api/verify/v1/permit-clearance
Authorization: Bearer svk_...            (a key with the right Driver permit clearance, Settings > API)
{"person": {"entra_object_id": "..."},   (or "ad_sid", or "system" + "external_id": a linked directory account)
 "owner": "site:Site North", "level": "B", "cleared": true, "valid_to": "2028-12-31"}
```

The person is found only through a linked directory account, never by name or personnummer. Every clearance is logged with its source (`admin:<name>` or `api:<system>`). Demo training key: `svk_demo-training-system-2026`. Database: `db/driver_permit.sql`.

![Driver permit, front and back](docs/screenshots/92-driver-permit-card.png)
![The twelve vehicle symbols](docs/screenshots/139-vehicle-symbols.png)
![Levels and symbols in Settings](docs/screenshots/91-permit-levels.png)
![Issuer issuing a cleared level](docs/screenshots/90-permit-issuer.png)

## Guests

A guest gets a **temporary card** and access that both end with the visit, at midnight after the last day. SISAL keeps who they visit and a phone number to that person, which the desk sees in the guest list, on the visit and next to the card.

| Step | Who | What happens |
|---|---|---|
| Pre-register (optional) | The host, under **My guests** | The guest gets a ticket by e-mail. No card and no access yet |
| Arrival | The desk, under **Guests** | *Arrived* for an expected guest, or *Register guest* for one who just came. The card is ordered and the access is asked for |
| Approval | Someone else at the site | Approves card and access in one step. **Not needed for a pre-registered guest**: the host and the desk are already two people |
| Hand-over | The desk | ID check. The host gets an e-mail that the card is issued and for how long |
| Acknowledge | The host | "Yes, my guest", or "I don't know this guest", which stops the card from being printed or handed over and shows in red at the desk. A card that the guest already has stops at once, and is taken back at check-out |
| Check-out | The desk | Card and access stop at once. A card that is not given back counts as lost |

- **The card** says GUEST in big letters across the photo's place, since no photo is taken. A guest who needs parking has a car symbol and the number plate there too. The host's phone number is not printed.
- **Parking** needs a number plate. On arrival the desk can correct it, if the guest came in another car.
- **Guest status** shows who is here, who is expected, every vehicle and whether it may park now. It is for signed-in admins and issuers and updates every 30 seconds.
- **Settings**, under Security policy: issuers may register guests (on), employees may pre-register (on), a guest's card and access need a second person (on), and the longest visit (30 days).
- The acknowledgement is a record. It does not replace the approval. "I don't know this guest" cannot be taken back: register the guest again if it was a mistake.
- A guest has no personnummer in SISAL, and gets no driver permit.

Demo: sign in as `adm-sara`. Maria Sandell (DEM 01A) is on site and Peter Hallberg (XYZ 98A) is expected. `anna` is their host.

| Guest card, with and without parking | Guests | Guest status |
| --- | --- | --- |
| ![](docs/screenshots/93-guest-card.png) | ![](docs/screenshots/94-guests.png) | ![](docs/screenshots/95-guest-status.png) |

| Register at the desk | Pre-register, as the host | My guests |
| --- | --- | --- |
| ![](docs/screenshots/96-guest-register.png) | ![](docs/screenshots/97-guest-preregister.png) | ![](docs/screenshots/98-my-guests.png) |

### How long guest details are kept

SISAL deletes a guest's details **30 days** after the visit: name, phone numbers, e-mail, number plate, cards and access. The time counts from check-out, or from the last day if the guest never came. The logs stay, without names.

For a **recurring guest** the inviter can choose 30, 60, 90, 180, 270 or 365 days, in the pre-registration form or under **My guests**, also for a guest who was registered at the desk. The choice follows the guest to their next visit to the same person. It never changes how long a card or access lasts.

Kept until it is settled: a guest who has not been checked out, is blocked, or has an open security report. The job runs every hour (`_clean_up()` in `main.py`).

### E-mail to guest and host

| Mail | To | When |
|---|---|---|
| Ticket, with a QR code | Guest | At pre-registration, otherwise when the card is handed over |
| Card issued, and until when | Host | When the card is handed over |
| Consent for the card, with a link | Guest | When the card is ordered |
| Answer to a reply about consent | Whoever replied | When the reply is saved or cannot be counted, if that [option](#consent-by-replying-to-an-e-mail-option) is on |
| Cancelled | Guest | When the host cancels a visit that had a ticket |

The ticket helps the desk find the visit. It opens no doors. At the desk the e-mail addresses are optional, and without one no mail is sent. A mail that fails never stops the visit; the visit shows what happened. The texts are in English.

- **Settings > E-mail (SMTP):** one default server, and for each site either *Use the default* or a server of its own. A site never uses the default server's password. **Test connection** and **Send** test the one you are looking at, and the installation check tests all of them.
- **Settings > Sent e-mail:** time, kind, site, server and outcome for the latest mails. It holds **no personal data**: no names, addresses or text.

![SMTP per site](docs/screenshots/99-smtp-site.png)

### API for guests and vehicles

The whole description is in [docs/API.md](docs/API.md#guests). The key needs the right **Read guests** (Settings > API). Give it to few systems, because the guest list holds names and phone numbers. For cars only, **Look up vehicles** is enough.

```
GET /api/verify/v1/guests?site=Site%20North        (site is optional)
Authorization: Bearer svk_...
```

```json
{"checked_at": "...", "guests": [{"ref": "<uuid>", "guest": "Maria Sandell", "company": "Exempel AB", "site": "Site North",
  "host": {"name": "Anna Lindqvist", "phone": "+46 ..."}, "status": "on_site", "first_day": "2026-12-22", "last_day": "2026-12-22",
  "vehicle": {"plate": "DEM 01A", "parking_allowed": true}}]}
```

`status` is `expected`, `missed`, `waiting` (for approval), `ready` (card to hand over), `on_site` or `overdue` (not checked out).

```
POST /api/verify/v1/vehicle
{"plate": "dem-01a", "site": "Site North"}
```

```json
{"checked_at": "...", "known": true, "parking_allowed": true, "expected_today": false, "site": "Site North", "last_day": "2026-12-22"}
```

The vehicle answer has no names, so it suits a parking barrier. An unknown car gets `false`. Spaces, dashes and case do not matter. Demo key: `svk_demo-parking-barrier-2026`. Database: [`db/guests.sql`](../db/guests.sql).

## Scanning with a USB scanner

A USB scanner works on **every admin page**, for admins and issuers. It needs no driver: in keyboard mode it types the code and presses Enter. SISAL recognises a scan by its speed and form, keeps it out of the field the cursor is in, and shows the answer on top of the page. A half-filled form stays as it was. An answer disappears after 60 seconds.

| Scan | Where | What happens |
|---|---|---|
| **A card, to check it** | Any page, or **Scan a card** | Green *Active* or red *Not active* with the reason, the card and the name. For a card from another site, only the status |
| **A card, to reissue it** | **Scan a card → Reissue the card** | Opens the reissue form for the holder. The identity check and the approvals are the same as always |
| **A passport or driving licence (körkort), as ID** | While the identity check or the hand-over is open | Compares it with the person. [See below](#passport-or-driving-licence-as-id) |
| **A guest's ticket, to check them in** | Any page | Finds the visit. *Check in* does the same as *Arrived* under Guests. **Off by default** |
| **A guest's card, to check them out** | Any page | Adds *Check out guest*. **Off by default** |

The two guest scans are turned on together under **Security policy → Guests**. Database: [`db/guest_scan.sql`](../db/guest_scan.sql).

| Check a card | Reissue |
| --- | --- |
| ![Active card with photo and name](docs/screenshots/110-scan-check.png) | ![The reissue form opened by a scan](docs/screenshots/111-scan-reissue.png) |

| Guest in | Guest out | The setting |
| --- | --- | --- |
| ![A scanned ticket with the visit and a Check in button](docs/screenshots/115-guest-check-in.png) | ![A guest's card with a Check out button](docs/screenshots/116-guest-check-out.png) | ![The guest scan setting](docs/screenshots/114-guest-scan-setting.png) |

### Passport or driving licence as ID

When a card or an enrolment code is given out, the guard checks an ID document and chooses which kind it was: **passport, national ID card or driving licence**. SISAL saves only the kind, with the card and in the log. It never saves the number of the document. The guard can do the whole check by eye, and the page says what to compare.

A scan is a help on top of that. It works while the identity check or the hand-over is open:

| Scan | What is in it | What SISAL compares |
|---|---|---|
| **Swedish passport:** the two lines with `<<<` under the photo | Name, birth date, expiry date and personnummer | The personnummer and the expiry date |
| **Passport from another country:** the same two lines | Name, birth date and expiry date. No Swedish personnummer | The birth date, the name and the expiry date |
| **Swedish driving licence:** the square code on the back | Only the personnummer or samordningsnummer ([TSFS 2012:60, 7 §](https://www.transportstyrelsen.se/TSFS/TSFS%202012_60k.pdf)) | The number. The expiry date is checked by eye |

- **A match does not show that the document is genuine.** Neither code is signed. The guard still compares the photo and looks at the document, and the page says so. SISAL does not read the chip in the passport.
- At the hand-over, a match fills in the kind of document, and a mismatch empties it. The guard still presses the button.
- **What was scanned is never shown, stored or logged.** The browser sends it to the server, which answers with a result. The security log says only that a passport or licence matched a person, or did not.
- After four documents that belong to somebody else, the check stops for that person and admin for an hour, passports and licences together. Otherwise an issuer, who sees a masked personnummer, could find the hidden digits by trying.
- **Names** are compared as passports write them: *Åsa Öberg* is `OEBERG<<AASA`. The passport may have more names than SISAL. If the names differ, the guard is asked to compare them by eye. When the personnummer is the same, the name does not matter.
- **A guest** has no personnummer or birth date in SISAL. Then a passport is compared by name and expiry date only, and a driving licence by eye.

The lines follow [ICAO Doc 9303 part 4](https://www.icao.int/publications/documents/9303_p4_cons_en.pdf), and their check digits show whether they were read correctly. The place of the personnummer comes from the specimen of a Swedish passport in the EU register PRADO (SWE-AP-03002). If a newer passport does not have it there, SISAL compares the name and birth date instead.

| Passport, match | Passport, no match | At the hand-over |
| --- | --- | --- |
| ![The personnummer in the passport is the person's](docs/screenshots/125-passport-match.png) | ![The passport belongs to somebody else](docs/screenshots/126-passport-other.png) | ![A match has filled in Passport](docs/screenshots/127-passport-hand-over.png) |

| Driving licence, match | Driving licence, no match |
| --- | --- |
| ![The licence belongs to the person](docs/screenshots/112-licence-match.png) | ![The licence belongs to somebody else](docs/screenshots/113-licence-other.png) |

### Setting up the scanner

Choose a **2D** scanner (imager). A 1D scanner cannot read QR or Data Matrix codes, for example the common Zebra/Symbol LS2208 and the Honeywell Voyager 1470g**1D**. Symbol scanners are now sold and documented by Zebra.

| Setting | Zebra and Symbol | Honeywell |
|---|---|---|
| Keyboard mode | *USB HID Keyboard* (the default on DS2208 and DS4608) | *USB PC Keyboard* |
| Enter after the code | *Add an Enter Key* | *Add CR Suffix* |
| Same layout as the computer | *USB country keyboard type* | *Program Keyboard Country*, Sweden |
| Numeric keypad | *Keypad Emulation* off | *Numeric Keypad Mode* off |
| Codes on phones, for guests' tickets | *Mobile Phone/Display Mode* | *Mobile phone read mode* |
| Passports (reads text, off from the factory) | *OCR-B*, with the variant *Passport* | *Passport Template* |
| Program for the settings | 123Scan | EZConfig for Scanning |

The settings are made by scanning codes in the manual for the model: for example [Zebra DS2208](https://www.zebra.com/content/dam/support-dam/en/documentation/unrestricted/guide/product/ds2208-prg-en.pdf) and [Honeywell Voyager XP 1470g](https://katalog.atcomp.cz/katalog/EPHV1470USB/User-Guide.pdf) (a reseller's copy).

**Passports need a scanner that reads text (OCR), not only codes.** What the makers write:

| Scanner | Passports |
|---|---|
| Zebra DS4608 | Yes: the [data sheet](https://zebra.com/gb/en/products/spec-sheets/scanners/general-purpose-scanners/ds4608-sr.html) names passport reading |
| Zebra DS8108, DS8208 | The manuals have a chapter on OCR. Ask the seller about passports |
| Zebra DS2208 | No: the manual has no chapter on OCR. Cards and driving licences work |
| Honeywell Xenon XP 1950g | Yes, with the *Passport Template* in Honeywell's [OCR guide](https://www.htz.com.tw/files/honeywell/manual/xenon_ocr_programming_user_guide.pdf) (a reseller's copy). A [reseller](https://www.alcaidc.com/public/newsinfo.aspx?emailID=807) writes that no OCR licence is needed |
| Honeywell Voyager XP 1470g | The data sheet lists OCR but not passports. Ask the seller |

The two lines can come in one go or with Enter after each. SISAL accepts both.

Then open **Scan a card → Test the scanner** and scan the code there. It tells you which setting is wrong. The usual fault is a scanner set to a US keyboard on a Swedish computer. Cards still scan then, because SISAL allows for the changed signs.

![Scanner test that found a wrong keyboard layout](docs/screenshots/117-scanner-test.png)

This has been tested with simulated key presses, **not yet with a real scanner, a real passport or a real driving licence**.

## Directory accounts (AD, Entra ID, other)

A person can be linked to their accounts in other directories. These links are used for matching and sync only. They never let anyone sign in: sign-in identities are a separate thing (`person_identity` in `db/holder_identities.sql`).

- **Active Directory:** the account's SID (`objectSid`, a domain account `S-1-5-21-…-RID`, built-in accounts refused), optionally the `objectGUID`, which stays the same when the account moves to another domain, and the domain.
- **Entra ID:** the user's object ID and the tenant ID, both GUIDs.
- **Other:** a system name and the ID that system uses.
- Values are checked and stored in one form (`sisal_web/directory_ids.py`), so searching People for a SID or GUID finds the person. One directory account can belong to one person only. Full admins only; issuers do not see them. Every change is logged.
- **The tenant ID and AD domain are set on the organisation** (Settings > Directories), for the own company and for each partner. People inherit them live, so a change reaches everyone without their own value. A person can have their own value where it differs.

Database: `db/directory_links.sql` (table `person_directory_link`, plus `entra_tenant_id` and `ad_domain` on `organisation`).

![Directory accounts on a person](docs/screenshots/78-directory-accounts.png)
![Tenant ID and domain per organisation](docs/screenshots/80-directories-settings.png)

## Database, e-mail and installation check (Settings)

- **Database:** shows the PostgreSQL connection the app uses, with the files it needs (CA, client certificate and key, with their permissions and expiry), and a **Test connection** button. That test signs in as each of the two logins, and checks TLS 1.3, role membership, and that the login owns no tables. The connection itself is set in the service environment (`SISAL_DB_*`), never from the web, because a page that could change it could send the data elsewhere. In demo mode, the page says plainly that no database is in use.
- **E-mail (SMTP):** server, port, STARTTLS or TLS (never plain text), user name, sender. There is one default server, and each site can have its own (see [Guests](#guests)). The password is write-only: it is encrypted with the data key and never sent back to a browser. **Test connection** checks the certificate and signs in. **Send** sends one test mail.
- **Installation check:** pass, warning, fail or info for each part: mode, whether pages and code match the [signed release](docs/RELEASES.md), HTTPS, separate admin host, client certificates, trusted proxies, database settings and certificates, data keys and their file permissions, SMTP, admins with the setup right and passkeys, the emergency account and its keys, unreviewed emergency sign-ins, leftover demo codes and keys, second-approver policy, company details on the card, the backups, the security log and its copy, and open security reports. **Run live check** also connects to the database and the mail server. Everything runs on the server; tests are logged.

| Installation check | Database | E-mail |
|:---:|:---:|:---:|
| ![Installation check](docs/screenshots/86-install-check.png) | ![Database](docs/screenshots/87-database.png) | ![E-mail](docs/screenshots/88-smtp.png) |

## Backup and restore

Settings > Backup makes encrypted backups on a schedule, and restores them. For admins of every site with the setup right.

![The backup page](docs/screenshots/156-backup.png)

| | Full backup | Settings and accounts |
|---|---|---|
| **Has** | Everything: people, cards, pictures, access, guests, settings, accounts and logs | All settings, and the accounts that sign in with SISAL itself, with the people who have them |
| **Leaves out** | Nothing | Cards, pictures, access, guests, logs, and accounts that sign in through an identity provider |
| **From the start** | Every day at 02:00, kept 30 days | Every day at 02:30, kept 90 days |

- **Schedule:** every 6 or 12 hours, every day or every week, in Swedish time. A time that passed while the server was off is caught up once. **Back up now** makes one at once.
- **Kept:** 7 to 365 days. The date is in the signed file, so a shorter time later deletes no older backups. The newest good one of each kind is never deleted.
- **When something fails** it shows on the page, in the security log, and as a failure in the installation check and on the security dashboard. SISAL tries again after an hour.

**Which accounts are not federated?** Those that sign in with a password, app or passkey in SISAL. That is every account today, since sign-in through Entra ID, BankID or Freja is not built. A [directory link](#directory-accounts-ad-entra-id-other) does not count: it is only for matching, and a linked person whose account was left out could not sign in after a restore. When federated sign-in comes, it must set `Account.provider`, and those accounts are then left out.

### The recovery key

| Shown once | A second admin approves |
|---|---|
| ![The recovery key](docs/screenshots/154-recovery-key.png) | ![Approve the key](docs/screenshots/155-approve-recovery-key.png) |

- **The server can make backups, but not read them.** It has only the public half. The recovery key is shown once, and is never saved. **If it is lost, so are the backups.**
- **Two admins:** one makes the key and types it back, and another approves it. Whoever has the key can read everything in the backups, so one hijacked account must not be able to put its own key in place.
- **Encryption:** AES-256-GCM, with a new key for each file, sealed with HPKE (RFC 9180, ML-KEM-768 + X25519), which also holds against later quantum computers. An Ed25519 signature shows that this installation made the file, and that nothing has been changed.
- **Test** opens a backup with the key and shows what a restore would do, without changing anything. Do it now and then: a backup nobody has opened is only a hope.

### Restore

| Ask | Another admin sees what will happen | Done |
|---|---|---|
| ![Ask for a restore](docs/screenshots/158-ask-for-restore.png) | ![What a restore does](docs/screenshots/159-restore.png) | ![Restored](docs/screenshots/160-restored.png) |

One admin asks, and another carries it out with the recovery key, within 24 hours. Both prove their passkey again. A full backup of the state before is made first, so a restore can be undone. Then everybody is signed out.

**What has been stopped stays stopped.** Otherwise an old backup would open doors for a stolen card:

- Cards that have ended or are held, blocks, access that ended early, revoked keys and clearances, and answers about consent stay as they are now.
- A [quick login screen](#quick-login-screen-for-issuers) comes back with its name and people, but never with an old computer. One that is connected now stays connected, and one that was deleted must be connected again.
- Guests whose details have been deleted stay deleted. A second approver that is on stays on.
- The security log, the door log and the other histories are not turned back.
- Accounts keep the sign-in methods and admin rights they have now. The switch **Also put back sign-in methods and admin rights** changes that, for when accounts are what went wrong. A stolen passkey that was removed then works again.

Cards and people added after a full backup are gone, and those cards stop working. The page says how many before you go on. *Settings and accounts* touches no people, cards or access, and keeps places, doors, zones and groups that were added later.

### On a new server

When everything is lost there is no page to open. Set these on the server and start SISAL. It then starts with the backup, exactly as it was:

```bash
SISAL_RESTORE_FILE=/path/sisal-full-….sisalbackup
SISAL_RESTORE_KEY_FILE=/run/recovery-key       # the recovery key, in a file that you delete afterwards
```

Remove them after the start, or the next start goes back to the same backup. A web page can only restore this installation's own backups, so that nobody can bring in a prepared one. Nothing is there to compare with, so check the copy of the security log for what was stopped after the backup.

### Setting it up

- `SISAL_BACKUP_DIR` is the folder, set on the server and never in the web pages. It must exist, and only SISAL may write in it (`chmod 700`). With the systemd unit, also add it to `ReadWritePaths`.
- **Keep copies elsewhere**, best where the SISAL server cannot delete them. The download button gives the encrypted file. Copying to another server is not built in.
- **Keep the recovery key away from the backups**, on paper in two places.
- Backups hold personal data for as long as they are kept, also of people who have been deleted since. Write that time in your record of processing.
- **PostgreSQL:** the web app must not be able to read every row, so a program of its own makes the full backup, with the same file format and keys. See [`db/backup.md`](../db/backup.md).

## Security log (NIS2)

Administration > Security log shows who did what, from where, when and how it went: sign-ins, refused attempts, changes, admin actions, look-ups of personal data and system events. It follows MCFFS 2026:11, the rules for the Swedish Cybersecurity Act. **[docs/SECURITY_LOG.md](docs/SECURITY_LOG.md)** has the details, and says what must be logged outside SISAL.

- **Protection:** SISAL has no function to change an entry. Each entry holds the hash of the one before, so a changed or missing entry shows. The chain is checked every hour and when the page opens.
- **Copy:** every entry is sent at once to another server over TLS (`SISAL_LOG_HOST`). Someone who takes over the SISAL server cannot change that copy.
- **Retention:** 12 months from the start. An admin with the setup right can choose 6 to 120 under Security policy. A shorter time deletes nothing extra for 30 days.
- **Who:** full admins read it, those with the setup right export it, and issuers cannot see it. An admin of one site sees the entries of that site. Opening and exporting it is logged.

![Security log](docs/screenshots/107-security-log.png)

| Only failed and refused | Retention setting |
|---|---|
| ![](docs/screenshots/109-log-refused.png) | ![](docs/screenshots/108-log-retention.png) |

## Signed releases and tampering alarm

SISAL can be delivered as a signed container image. The server refuses to start an image that is not signed with your key, and nothing in the container can be changed while it runs. Every hour SISAL also compares its pages and code with the signed list of checksums. If something differs, every admin sees a red warning, and the security log and the log server get an alarm. **[docs/RELEASES.md](docs/RELEASES.md)** says how to make a key and a release, and what this cannot see.

![A changed page raises an alarm](docs/screenshots/171-release-changed.png)

## Security dashboard

Administration > Security dashboard shows what needs attention as panels. **The role decides which panels exist**, on the server, so data never reaches someone without the right:

| Panel | Issuer | Admin | Admin with setup right |
|---|---|---|---|
| My security reports | yes | | |
| Open security reports | | yes | yes |
| Held cards, lost and stolen cards | own site | yes | yes |
| Denied at doors (24 h), blocked people, locked and failing sign-ins, failed and refused from the security log (24 h), sign-in method changes | | yes | yes |
| Pages and code, compared with the signed release | | yes, for every site | yes, for every site |
| Emergency sign-ins to review, personnummer reads, API keys, installation check | | | yes |

**Each admin chooses** which of their panels to show and in what order ("Choose panels"). An admin with the setup right also sets the default for each role. A role never gets panels beyond its rights, and if someone's role changes, panels they may no longer see disappear at once.

![Security dashboard](docs/screenshots/84-secdash-admin.png)
![Choosing panels](docs/screenshots/85-secdash-choose.png)

## Personnummer validation

One validator, `sisal_web/personnummer.py`, is used wherever a personnummer is entered or stored (person records, search, masking). The browser has the same rules in `frontend/src/lib/personnummer.ts` for instant feedback, and the server always has the final say. Both are tested against the same vectors in `tests/personnummer_vectors.json` (`pytest` and `npm run test:pnr`).

Rules, from folkbokföringslagen 18 and 18 a §§ and Skatteverket SKV 704:

- `YYYYMMDD-NNNC` or `YYMMDD-NNNC`, with or without the separator. In the ten-digit form, `+` means the person is 100 or older. That decides the century.
- The check digit C is the Luhn (mod 10) sum over `YYMMDDNNN`.
- The birth date must exist and not be in the future.
- A **samordningsnummer** (coordination number) has 60 added to the day, so the day is 61 to 91. It is accepted the same way.
- Everything is stored in one form, `YYYYMMDDNNNC`, so a search finds the same person whichever form is typed.

![Invalid personnummer in the search box](docs/screenshots/77-pnr-invalid.png)

## Company name and logo

Under **Setup and settings → Company and logo**, an admin with the setup right uploads, replaces or deletes the logo and sets the company name.

- **Upload:** PNG, JPEG or WebP, up to 2 MB and 4000 px. SVG is refused, because it can carry scripts. The server decodes the picture and writes fresh PNGs, which drops metadata and anything hidden in the file. Empty margins are trimmed, so every logo scales the same way.
- **Two versions from one picture:** web (fits 512 × 128, shown at most 32 px high in the menu and on the sign-in pages) and card (fits the band's 120 × 20 design px, rendered 4× for a 300 dpi card printer). The card version can be white in one colour, which reads well on every band colour, or in the logo's own colours.
- **One scale (50–100 %)** sets the size on the pages and on the card together, with a live preview of the menu and of the three card bands at actual size.
- Without a logo, the band shows the company name, as in the agreed design. A printed card keeps the logo it was printed with, because the logo is embedded in the frozen layout.
- Anyone can read the logo (`/api/branding/logo/web.png?v=<version>`, cached for a year because the version is in the URL). Changes are logged.

| Settings | Card with logo | Sign-in page |
| --- | --- | --- |
| ![](docs/screenshots/50-branding.png) | ![](docs/screenshots/33-card-front-logo.png) | ![](docs/screenshots/52-login-logo.png) |

## Security, in short

**Sign-in and MFA**
- Public site: password (argon2id) plus a TOTP code or a passkey. A passkey alone also works, because a passkey with PIN or fingerprint counts as two factors.
- Admin site: passkey with user verification only. Admins have no password; the first passkey is registered with a one-time enrolment code given after an ID check (see above). In production, `open_admin_session()` in `admin_accounts.sql` opens the admin session in the database, and the database itself refuses fewer than two factors.
- Each site is its own WebAuthn relying party, so an admin passkey only works on the admin host. Phishing-resistant origin checks, single-use challenges, and detection of cloned keys through the signature counter.
- Each TOTP code works only once. The TOTP secrets are stored encrypted.
- An account locks for 15 minutes after 5 failed attempts. Login is rate-limited per IP and per username, in nginx and in the app. The lock also counts for the app code after a right password, but **not for a passkey**: it cannot be guessed, and otherwise anyone who knows a username could keep its owner out. A wrong username and a wrong password get the same answer, and take the same time.

**Sessions**
- The session cookie is a random token named `__Host-sisal`, with `HttpOnly`, `Secure`, `SameSite=Strict` and no `Domain`. The server stores only its hash. The token is replaced at every step up, and on logout it is dropped on the server.
- Inactivity limits: 15 minutes on the public site, 10 minutes on the admin site. Absolute limits: 8 hours and 4 hours (1 hour for emergency accounts). Blocking a person signs them out everywhere at once.
- Several people can be signed in in one browser, but only one session is open. No token opens a locked one: it takes its owner's second factor, and gets a new token. See [Switching user](#switching-user-and-quick-login).
- CSRF protection: an `Origin` and `Sec-Fetch-Site` check, a per-session token in a header, and JSON-only requests.

**Separation**
- The admin site gets its own host name, open only to the internal network, with a client certificate checked by nginx. The app does not start in production unless `SISAL_REQUIRE_ADMIN_CLIENT_CERT=1`, and then refuses admin calls that nginx has not checked. The admin and settings API returns 404 on the public host, and the other way round.
- Phones reach one page without a client certificate, on a host of its own: the approval of a quick login ([what phones can reach](#what-phones-can-reach)).
- The admin code is in a separate JavaScript bundle that the public site never serves.
- The [emergency account](#emergency-account-break-the-glass) takes two security keys together, is confirmed by a second admin, and cannot change its own keys.
- Admin accounts are separate from ordinary logins, as `admin_accounts.sql` requires. Nobody approves their own request, blocks themselves, confirms a right they gave or received, or reviews their own emergency use.

**Data and database**
- Every database call uses TLS 1.3 with `sslmode=verify-full` and client-certificate login (`deploy/postgresql.md`). The app checks `pg_stat_ssl` when it starts.
- There are two database logins, `app_user` and `app_admin`, and neither owns a table, so row-level security always applies. `app.actor_id` and `app.admin_session` are set per transaction with `SET LOCAL`.
- Names, personnummer and TOTP secrets are encrypted with AES-256-GCM, and the ciphertext is bound to its table, column and row. The format is byte-compatible with `DataKey` in `sisal_keys.py`. Personnummer is searched through a blind index (HMAC). Showing one needs a stated reason, and every reading is logged. A search sends the words in the body, so they never land in an address or a log. After four searches in an hour for a number that only differs from a masked one in its hidden digits, that admin cannot search by personnummer for an hour.
- Pages and code are compared with a signed release, and the container is read-only ([Signed releases](#signed-releases-and-tampering-alarm)).
- The security log cannot be changed, and is copied to another server over TLS ([Security log](#security-log-nis2)).
- Strict CSP (`script-src 'self'`), HSTS preload, `frame-ancestors 'none'`, `no-referrer`, `no-store` on API responses, and no public API docs.

## Tests

```bash
python -m pytest -q tests                                        # security, rule, card, schedule, picture, guest, scan, enrolment, logo, verification, issuer, site, user switching, quick login, backup and security log tests, with a software passkey
SISAL_TEST_PG_DIR=/path/to/certs python -m pytest tests/test_db_tls.py   # 5 TLS tests against real PostgreSQL
```

## Not done yet (before production)

1. **`PgRepo`**: the PostgreSQL version of `repo.py`. The real tables for person, employment, partner and approvals exist only as diagrams (design concept, chapter 14), so the views run on the in-memory `DemoRepo` for now. Enrolment codes and the factor history need their own tables there too. `SISAL_MODE=production` stops with a clear message until `PgRepo` exists.
2. **Shared session store.** Sessions, and the codes on the quick login screens, are kept in memory, so run one worker. For more workers, keep sessions in `admin_session` and a matching user-session table.
3. **Sign-in through Entra ID, BankID or Freja (OIDC)**, linked through `person_identity`. BankID or Freja could also replace the in-person ID check for enrolment codes.
4. **A notice by e-mail or SMS** when a sign-in method changes. Today the change shows only on the security page and in the log. The same goes for the alarm about a site without contact.
5. **OAuth for the consent mailbox**, so that Microsoft 365 can be used, and consent by SMS.
6. **A log server** for the copy of the security log, and logs from nginx, the servers, PostgreSQL and the network ([docs/SECURITY_LOG.md](docs/SECURITY_LOG.md#before-you-go-live)).
7. **Backup page for PostgreSQL.** The full backup of the database works with `backup_db.py`. The page, and the separate backup of settings and accounts, need `PgRepo`.
8. **The data-keys passphrase** from a systemd credential or an HSM, and key rotation through `crypto_key`.
9. **An outside check of the server**, such as Wazuh. SISAL checks its own files, but someone with root can also change the check ([docs/RELEASES.md](docs/RELEASES.md#what-it-cannot-see)).
10. **Site servers from the real database**, and a way to replace or remove one ([docs/SITE_SERVER.md](docs/SITE_SERVER.md#what-is-not-built)).
11. **An independent penetration test before launch**, as the design concept recommends.

## Layout

The [code guide](docs/CODE_GUIDE.md) explains how the parts work together and where to make common changes.

```
sisal_web/          FastAPI app: config, security, sessions, auth (MFA), crypto, db, repo, views/
frontend/           React + shadcn/ui; index.html = public bundle, admin.html = admin bundle, phone.html = the page for phones
deploy/nginx/       nginx config for the public, admin and phone hosts, headers and proxy snippets
deploy/kong/        Kong OSS config, ready for a future partner API
deploy/systemd/     hardened service unit, the backup of the database with its timer, and the service at a site
deploy/postgresql.md TLS and pg_hba setup
deploy/demo-smoke-test.sh  checks a built demo image
deploy/release-smoke-test.sh  makes a signed release, and checks that changed ones are refused
Dockerfile          the demo and the release image; compose.demo.yml starts the demo
tests/              pytest, including a software WebAuthn authenticator
```
