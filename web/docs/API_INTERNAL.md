# Every address in SISAL

> **Made by `list-api.py`. Do not edit by hand.** Run `python docs/list-api.py` from `web/` after adding or changing an endpoint.

SISAL's own pages use most of these. They take a session cookie and a CSRF token, and **can change without notice**, so do not build another system on them. Other systems use the [API for systems](API.md), and [INTEGRATIONS.md](INTEGRATIONS.md) says how to connect them.

- **Send** lists the fields of the JSON body. `?` means optional, and *query* means that it goes in the address. Types and limits are in the file named above each table.
- **Who** is what the address asks for before it runs. The rules in `repo.py` can refuse more, see [the code guide](CODE_GUIDE.md#who-may-call-what).
- *Fresh* means that a second factor was proven in the last five minutes.
- **What** is the docstring in the code.

## Sign-in and session

Both hosts. Without a role in the table, the address checks the stage of the session itself. Code: [`sisal_web/auth.py`](../sisal_web/auth.py), [`sisal_web/views/quick.py`](../sisal_web/views/quick.py).

| Address | Send | Who | What |
|---|---|---|---|
| `GET /api/auth/me` |  |  | What the browser needs to choose a page: the stage, the CSRF token and, when signed in, the account, its sign-in methods and its latest changes. The frontend asks for this on every page change. |
| `POST /api/auth/login` | `username`, `password`, `reason`? |  | First step with a password. It never signs anyone in by itself: the session gets the stage 'mfa'. An unknown user, a wrong password and an account for the other site all get the same answer. |
| `POST /api/auth/enrol` | `username`, `code` |  | Redeem a one-time enrolment code. The session may only register one second factor. |
| `POST /api/auth/totp` | `code` |  | Second step with an authenticator app, after the password. |
| `POST /api/auth/reauth/totp` | `code` | Anyone signed in | Step-up before a change to the second factors. |
| `POST /api/auth/totp/setup` |  | Enrolment session, or signed in with a fresh proof | Start adding an authenticator app: a new secret and its QR code. Nothing is saved until totp_confirm(). |
| `POST /api/auth/totp/confirm` | `code` | Enrolment session, or signed in with a fresh proof | Save the app once the person has shown a correct code from it. |
| `POST /api/auth/totp/remove` |  | Enrolment session, or signed in with a fresh proof | Remove the app. Refused if it is the only second factor. Signs the account out everywhere else. |
| `POST /api/auth/passkey/options` |  |  | Sign-in options. After a password: only this account's keys. Before: passwordless. |
| `POST /api/auth/passkey/verify` | `credential`, `name`?, `reason`? |  | Finish a passkey sign-in, or a step-up when the person was already signed in. |
| `POST /api/auth/passkey/register/options` |  | Enrolment session, or signed in with a fresh proof | Start registering a passkey. Needs an enrolment session or a recent proof. |
| `POST /api/auth/passkey/register/verify` | `credential`, `name`?, `reason`? | Enrolment session, or signed in with a fresh proof | Save the new passkey. In an enrolment session this also ends the session. |
| `POST /api/auth/passkey/remove` | `id` | Enrolment session, or signed in with a fresh proof | Remove a passkey. The last second factor cannot be removed. Signs the account out everywhere else. |
| `POST /api/auth/logout` |  |  | Sign out the person who uses the browser now. Others who are signed in in it stay locked in the list. |
| `POST /api/auth/switch` |  | Anyone signed in | Lock my session and show the sign-in page, so that somebody else can use the browser. I stay signed in. |
| `POST /api/auth/resume/totp` | `code`, `ref` |  | Continue as a person in the list, with a code from their app. |
| `POST /api/auth/resume/options` | `ref` |  | Continue as a person in the list, with one of their passkeys. No other passkey is accepted. |
| `POST /api/auth/resume/verify` | `credential`, `name`?, `reason`? |  | Finish what resume_options() started. |
| `POST /api/auth/logout-all` |  |  | Sign out everybody in this browser. Needs no second factor: ending a session gives nobody anything. |
| `POST /api/auth/password` | `current`, `new` | Enrolment session, or signed in with a fresh proof | Change my own password. Needs the current one and a factor proven in the last 5 minutes. Signs me out everywhere else. Wrong tries count towards the lock, as at sign-in. |
| `GET /api/auth/agreements` |  | Anyone signed in | What I have confirmed and consented to, with dates. |
| `GET /api/auth/notice` |  | Anyone signed in | The notice, and when I confirmed it. |
| `POST /api/auth/notice` | `version`, `lang` | Anyone signed in | I have read the notice. |
| `POST /api/auth/quick/codes` |  |  | New QR codes for everybody on the screen, and who of them is signed in on this computer. The page calls it by itself, so it does not count as activity: a screen that nobody uses still signs everybody out in the end. |
| `POST /api/auth/quick/poll` |  |  | Has anybody approved? Then this browser is signed in as that person. Otherwise: who has scanned and is about to. |
| `POST /api/auth/quick/open` | `code` |  | What the phone shows after the scan: who signs in and where, and the options for their passkey. |
| `POST /api/auth/quick/approve` | `code`, `credential` |  | The passkey on the phone. The computer is signed in at its next question, and the phone is not. |

## Card holders

Public host. Own data only. Code: [`sisal_web/views/user.py`](../sisal_web/views/user.py).

| Address | Send | Who | What |
|---|---|---|---|
| `GET /api/user/overview` |  | Card holder | Everything the user pages show, for the signed-in person only. |
| `POST /api/user/cards/report` | `card_id`, `reason` | Card holder | Report your own card. It stops at once. |
| `POST /api/user/requests` | `zone`, `place`, `reason` | Card holder | Ask for access. An admin decides. |
| `GET /api/user/catalog` |  | Card holder | The places to choose from, the organisation and its sites, and the zones that are used at each. |
| `GET /api/user/cards/{card_id}/preview` |  | Card holder | Your own card only, as it looks (or will look). For viewing; it cannot be printed from here. |
| `GET /api/user/cards/{card_id}/consent` |  | Card holder | The consent text for my card in both languages, and my latest answer. |
| `POST /api/user/cards/{card_id}/consent` | `gdpr`, `ssl`, `read`?, `lang` | Card holder | Save my answer with the card. |
| `GET /api/user/guests` |  | Card holder | The people who visit me, the latest 50, and what the form needs. |
| `POST /api/user/guests` | `name`?, `person_id`?, `company`?, `site`, `phone`, `email`, `guest_phone`, `guest_email`, `first_day`, `last_day`, `plate`?, `keep_days`? | Card holder | Register a guest before they come, and send them a ticket. The rules are in DemoRepo.preregister_guest(). |
| `POST /api/user/guests/{vid}/keep` | `days` | Card holder | How long the details of a recurring guest of mine are kept after a visit. |
| `POST /api/user/guests/{vid}/answer` | `known` | Card holder | Acknowledge that my guest has a card and how long it lasts, or say that I do not know them. |
| `POST /api/user/guests/{vid}/cancel` |  | Card holder | Cancel a guest who has not come yet. They are told, if they had a ticket. |

## Partner companies

Public host. Own company only. Code: [`sisal_web/views/customer.py`](../sisal_web/views/customer.py).

| Address | Send | Who | What |
|---|---|---|---|
| `GET /api/customer/overview` |  | Partner company | Everything the customer pages show, for their own company only. |
| `GET /api/customer/agreement` |  | Partner company | The company's agreement about personal data and security: the text, how it stands, and its history. |
| `POST /api/customer/agreement` | `version`, `lang`, `gdpr`, `nis`, `may_sign`, `name`, `title`, `reference`? | Partner company | Accept for the own company. It covers all its people from now on. |
| `POST /api/customer/agreement/end` |  | Partner company | End the own company's agreement. |
| `POST /api/customer/staff` | `name`, `zone`, `site`? | Partner company | Register a new staff member. This creates a request that an admin decides on. |

## Holders of API keys

Public host, with a cookie of its own. Own keys only. `/open/` is without sign-in. Code: [`sisal_web/views/api_keys.py`](../sisal_web/views/api_keys.py).

| Address | Send | Who | What |
|---|---|---|---|
| `POST /api/keys/open/invitation` | `link` |  | What an invitation gives. Looking at it uses nothing up. |
| `GET /api/keys/open/registration` |  |  | May people register by themselves? |
| `POST /api/keys/open/register` | `name`, `email`, `company` |  | Register for API keys. A mail has the link that confirms the address. The answer is the same when the address already has an account. In the demo without a mail server, the link is in the answer. |
| `POST /api/keys/open/sign-up/options` | `link` |  | Start registering the passkey for an invitation. |
| `POST /api/keys/open/sign-up/verify` | `credential`, `link` |  | Use the invitation. The answer has the key, which is shown only now, and the holder is signed in. |
| `POST /api/keys/open/sign-in/options` |  |  | Start a sign-in, or prove again who you are. |
| `POST /api/keys/open/sign-in/verify` | `credential` |  | Finish it. A signature counter that does not go up may mean a copied passkey, so it is refused. |
| `GET /api/keys/me` |  | Holder of API keys | Who I am, my keys, and what the keys that I make may do. |
| `POST /api/keys/own` | `name` | Holder of API keys, fresh passkey | Make a key. It can ask if a card is active, and what an admin has let me do besides. It is shown only now. |
| `POST /api/keys/ask` | `scopes`, `purpose` | Holder of API keys | Ask the admins for more access. A new question replaces the one before. |
| `POST /api/keys/accept` | `link` | Holder of API keys, fresh passkey | Take one more key, from an invitation to somebody who has signed up before. The key is shown only now. |
| `POST /api/keys/{key_id}/reissue` | `overlap` | Holder of API keys, fresh passkey | Get a new key in place of my old one. It is shown only now. |
| `POST /api/keys/{key_id}/stop-old` |  | Holder of API keys | Stop the old key before its time, when the new one is in place. |
| `POST /api/keys/{key_id}/revoke` |  | Holder of API keys | Stop my key for good. Needs no fresh proof: stopping a key gives nobody anything. |
| `POST /api/keys/sign-out` |  | Holder of API keys | End my session. |

## Without sign-in

Public host. `/api/branding` and `/api/health` are on both. Code: [`sisal_web/views/branding.py`](../sisal_web/views/branding.py), [`sisal_web/views/consent.py`](../sisal_web/views/consent.py), [`sisal_web/views/scan.py`](../sisal_web/views/scan.py), [`sisal_web/main.py`](../sisal_web/main.py).

| Address | Send | Who | What |
|---|---|---|---|
| `GET /api/branding` |  |  | Company name, scale and logo version. No sign-in needed. |
| `GET /api/branding/logo/{variant}.png` |  |  | The picture itself. variant is web, card or card-white. |
| `POST /api/consent/view` | `link` |  | The text in both languages, and the latest answer. Reading it answers nothing. |
| `POST /api/consent/answer` | `link`, `gdpr`, `ssl`, `read`?, `lang` |  | Save the answer with the card. |
| `GET /api/scan/{qr_ref}` |  |  | Check a card by its QR code. At most 30 checks a minute per address. |
| `GET /api/health` |  |  | For monitoring. Says only that the app answers. |

## Administration

Admin host. Everyone is limited to their own sites. Code: [`sisal_web/views/admin.py`](../sisal_web/views/admin.py), [`sisal_web/views/schedule.py`](../sisal_web/views/schedule.py), [`sisal_web/views/site_offline.py`](../sisal_web/views/site_offline.py), [`sisal_web/views/site_visits.py`](../sisal_web/views/site_visits.py).

| Address | Send | Who | What |
|---|---|---|---|
| `GET /api/admin/dashboard` |  | Admin, not issuer | Counts and the ten latest door events at the admin's sites, for the overview. |
| `GET /api/admin/people` |  | Admin or issuer | The first 100 people that the admin may see. |
| `POST /api/admin/people/search` | `q`? | Admin or issuer | Search among the people that the admin may see. |
| `GET /api/admin/people/{pid}` |  | Admin or issuer | One person with everything this admin may see. Someone who has nothing to do with the admin's sites gives 404, as if they did not exist. |
| `POST /api/admin/people/{pid}/directory-links` | `kind`, `sid`?, `object_guid`?, `domain`?, `tenant_id`?, `object_id`?, `system`?, `external_id`? | Admin, not issuer | Link the person to their AD, Entra ID or other account. For matching and sync, never for sign-in. |
| `DELETE /api/admin/people/{pid}/directory-links/{link_id}` |  | Admin, not issuer | Remove a directory link. |
| `GET /api/admin/people/{pid}/permit-options` |  | Admin or issuer | Which driver permits this person can get, from whom, and which levels they are cleared for. |
| `POST /api/admin/people/{pid}/permits` | `owner`, `levels`, `years`? | Admin or issuer | Order a driver permit. The rules are in DemoRepo.order_permit(). |
| `POST /api/admin/people/{pid}/permit-clearances` | `owner`, `code`, `cleared`, `note`? | Admin, not issuer | An admin clears (or un-clears) a person for a level, so an issuer may then issue it. |
| `GET /api/admin/secdash` |  | Admin or issuer | Panels this admin's role may see, in the order the admin chose. Role-based on the server. |
| `POST /api/admin/secdash/prefs` | `panels`? | Admin or issuer | Save which dashboard panels this admin sees. |
| `POST /api/admin/secdash/defaults` | `role`, `panels` | Admin or issuer | Set the default panels of a role. secdash checks for the setup right. |
| `GET /api/admin/security-reports` |  | Admin, not issuer | Reports raised at the desk. Full admins only; the person never sees them. |
| `POST /api/admin/security-reports/{rid}/close` | `outcome` | Admin, not issuer | Close a security report. |
| `GET /api/admin/people/{pid}/identity` |  | Admin or issuer | For checking the person at the desk before a card or a code: photo, latest card, known facts. Logged. |
| `POST /api/admin/people/{pid}/licence` | `code` | Admin or issuer | Compare a scanned driving licence with the person. |
| `POST /api/admin/people/{pid}/passport` | `code` | Admin or issuer | Compare a scanned passport with the person. |
| `POST /api/admin/people/{pid}/enrolment` | `username`, `id_check`, `purpose` | Admin or issuer | After checking an ID document in person: a one-time code to register a second factor. Shown once, valid 30 minutes, never stored in clear. |
| `POST /api/admin/people/{pid}/pnr` | `reason` | Admin, not issuer | Show one full personnummer. Needs a reason, and is always logged. |
| `POST /api/admin/people/{pid}/block` | `blocked`, `reason`?, `site`? | Admin, not issuer | Block a person or lift the block. Someone who is blocked everywhere is also signed out everywhere. |
| `GET /api/admin/requests` |  | Admin or issuer | Access requests of the kind this admin may decide on, newest first, decided ones too. own marks those that someone else must decide. |
| `POST /api/admin/requests/{qid}` | `approve` | Admin or issuer | Approve or deny an access request. |
| `GET /api/admin/log` | `category`? (query), `problems`? (query), `q`? (query), `before`? (query) | Admin, not issuer | The security log, newest first, 200 entries at a time, and the latest 200 personnummer readings, as far as they concern the admin's sites. problems: only what failed or was refused. before: the entries older than this number. |
| `GET /api/admin/log/status` |  | Admin, not issuer | Is the log whole, how long is it kept, and does the copy on the other server work? |
| `GET /api/admin/log/export` |  | Setup admin of every site | The whole log as a file, one JSON object per line. `python -m sisal_web.seclog <file>` checks it anywhere. |
| `GET /api/admin/people/{pid}/photos` |  | Admin or issuer | The person's stored picture, and a new one that waits for approval. may_take: may this admin take a new one? Logged. |
| `GET /api/admin/photos` |  | Admin or issuer | New pictures that no ordered card brings along for approval, each with the stored one to compare with. |
| `POST /api/admin/photos` | `person_id`, `image`, `source`, `card_id`? | Admin or issuer | Store a picture that the desk has said yes to. The rules are in DemoRepo.add_photo(). |
| `POST /api/admin/photos/{photo_id}/review` | `ok` | Admin or issuer | Approve or reject a new picture. Not by the person who took it, while cards need a second approver. |
| `GET /api/admin/cards` |  | Admin or issuer | Cards on their way: ordered, approved or printed but not yet handed over. |
| `GET /api/admin/grant-options` | `person`? (query) | Admin or issuer | What this admin may give, for the forms: the places, and the zones at each. Issuers: public areas and parking at their site. The rules about cards and codes are those of the person's home site, or the default without a person. |
| `POST /api/admin/people/{pid}/cards` | `reason`, `design`?, `days`?, `note`?, `report_security`?, `hold`?, `photo_id`? | Admin or issuer | Issue or reissue a card. The rules are in DemoRepo.order_card(). |
| `POST /api/admin/people/{pid}/access` | `zone`, `place`, `days` | Admin or issuer | Give access at the desk. It may become a request, see DemoRepo.give_access(). |
| `GET /api/admin/guests` |  | Admin or issuer | Open visits at the admin's sites, the 100 latest ended ones, and what each site allows. |
| `POST /api/admin/guests` | `name`?, `person_id`?, `company`?, `site`, `host_name`?, `host_person_id`?, `host_phone`, `host_email`?, `guest_phone`, `guest_email`?, `last_day`, `zones`?, `plate`? | Admin or issuer | Register a guest with a temporary card and access. The rules are in DemoRepo.register_guest(). |
| `POST /api/admin/guests/{vid}/arrived` | `plate`? | Admin or issuer | A pre-registered guest is at the desk: order the card and give the access. |
| `POST /api/admin/guests/{vid}/check-out` | `card_returned` | Admin or issuer | End the visit. The card and the access stop at once. |
| `GET /api/admin/scan/ticket/{code}` |  | Admin or issuer | Staff scanned the ticket a guest got by e-mail: the visit, and whether the guest can be checked in now. |
| `GET /api/admin/scanner-test` |  | Admin or issuer | The code for the scanner test. It has the characters that a wrong keyboard layout or Caps Lock changes, and none that are dead keys on a Swedish keyboard. It is no card and no ticket, so a scan of it does nothing else. |
| `GET /api/admin/scan/{qr_ref}` |  | Admin or issuer | Staff opened the QR link on the admin host: the card with photo and the reason. Logged. |
| `GET /api/admin/cards/{card_id}` |  | Admin or issuer | One card with its layout. |
| `POST /api/admin/cards/{card_id}/approve` | `body` | Admin or issuer | Approve an ordered card, and with it a new picture. |
| `POST /api/admin/cards/{card_id}/print` |  | Admin or issuer | Records the print and returns the frozen layout. The browser then prints it at CR80 size. |
| `GET /api/admin/cards/{card_id}/consent` |  | Admin or issuer | The text in both languages, to show on the desk's screen, and the guest's address if there is one. |
| `POST /api/admin/cards/{card_id}/consent/shown` |  | Admin or issuer | The desk has turned the text to the holder. Enough for a hand-over when no part must be ticked. |
| `POST /api/admin/cards/{card_id}/consent` | `gdpr`, `ssl`, `read`?, `lang` | Admin or issuer | Save the answer. The signed-in admin is recorded as the witness. |
| `POST /api/admin/cards/{card_id}/consent/link` |  | Admin or issuer | A new link as a QR code, for the holder's own phone. |
| `POST /api/admin/cards/{card_id}/consent/mail` | `to` | Admin or issuer | Send the text and a link to the holder. Waits for the mail server, so the desk sees whether it went. |
| `POST /api/admin/cards/{card_id}/stop` | `reason` | Admin or issuer | Stop a card at once, without ordering a new one. |
| `POST /api/admin/cards/{card_id}/hand-over` | `id_check` | Admin or issuer | Hand over a printed card. It starts to work now. For a guest, the person visited gets an e-mail. |
| `GET /api/admin/schedules` |  | Admin or issuer | The schedules at the admin's sites, and the sites where one can be made. |
| `POST /api/admin/schedules` | `name`, `site`, `place`?, `days`, `opens`, `closes`, `breaks`?, `slot_minutes` | Admin, not issuer | Make a schedule. |
| `GET /api/admin/schedules/{schedule_id}` |  | Admin or issuer | The timetable with names. The look-up is logged. |
| `POST /api/admin/schedules/{schedule_id}` | `name`, `site`, `place`?, `days`, `opens`, `closes`, `breaks`?, `slot_minutes` | Admin, not issuer | Change the days, the hours or the place. Refused when a booked time would no longer exist. |
| `DELETE /api/admin/schedules/{schedule_id}` |  | Admin, not issuer | Delete the schedule. Everyone who has an invitation gets a mail that the time is cancelled. |
| `POST /api/admin/schedules/{schedule_id}/bookings` | `day`, `start`, `minutes`?, `email`?, `invite`?, `person_id` | Admin or issuer | Place a person in a free time. |
| `POST /api/admin/schedules/{schedule_id}/bookings/{booking_id}` | `day`, `start`, `minutes`?, `email`?, `invite`? | Admin or issuer | Move the person, or change the address. |
| `DELETE /api/admin/schedules/{schedule_id}/bookings/{booking_id}` |  | Admin or issuer | Free the time. The person gets a mail if they had an invitation. |
| `POST /api/admin/schedules/{schedule_id}/bookings/{booking_id}/done` | `done` | Admin or issuer | Tick off somebody who has been here. A handed-over card does it by itself. |
| `GET /api/admin/site-status` |  | Admin, not issuer | The servers at the admin's sites. |
| `POST /api/admin/site-status/told` | `site`, `card_id` | Admin or issuer | Note that the card has been stopped there. For issuers too, since they are the ones who call. |
| `GET /api/admin/offline-visits` |  | Admin, not issuer | The visits and the cards at the admin's sites. Opening it is logged, since it has names. |
| `POST /api/admin/offline-visits/cards` | `site`, `card_no` | Admin, not issuer | Add a blank card to a site. |
| `POST /api/admin/offline-visits/cards/{ref}/retire` |  | Admin, not issuer | The card is lost or worn out. |
| `POST /api/admin/offline-visits/{ref}/review` | `in_order`, `note`? | Admin, not issuer | Say whether a visit was in order. |

## Setup and settings

Admin host. A setup admin of some sites sees and changes only those. Code: [`sisal_web/views/api_keys.py`](../sisal_web/views/api_keys.py), [`sisal_web/views/backup.py`](../sisal_web/views/backup.py), [`sisal_web/views/branding.py`](../sisal_web/views/branding.py), [`sisal_web/views/emergency.py`](../sisal_web/views/emergency.py), [`sisal_web/views/quick.py`](../sisal_web/views/quick.py), [`sisal_web/views/settings.py`](../sisal_web/views/settings.py), [`sisal_web/views/site_link.py`](../sisal_web/views/site_link.py), [`sisal_web/views/site_offline.py`](../sisal_web/views/site_offline.py).

| Address | Send | Who | What |
|---|---|---|---|
| `GET /api/settings/api-keys` |  | Setup admin | Everything on the API pages: keys, invitations, holders, and what the admin may give. |
| `POST /api/settings/api-keys` | `scopes`, `sites`?, `name`, `valid_to`? | Setup admin | A key for a system that the admins look after. It is shown only now, and only its hash is kept. |
| `POST /api/settings/api-keys/{key_id}/change` | `scopes`, `sites`?, `name`, `valid_to`? | Setup admin | Change the name, the access rights, the sites or the last day. It counts at the next call. |
| `POST /api/settings/api-keys/{key_id}/reissue` | `overlap` | Setup admin | A new key in place of the old one, for a key without a holder. It is shown only now. |
| `POST /api/settings/api-keys/{key_id}/revoke` |  | Setup admin | Stop a key at once. It cannot be turned on again. |
| `POST /api/settings/api-keys/invitations` | `scopes`, `sites`?, `name`, `email`, `company`, `system`, `days`? | Setup admin | Invite somebody outside to sign up for a key and look after it. The mail has a link that works once, for a week. |
| `POST /api/settings/api-keys/invitations/{invite_id}/renew` |  | Setup admin | Send an invitation again, with a new link. The old link stops working. |
| `POST /api/settings/api-keys/invitations/{invite_id}/withdraw` |  | Setup admin | Take an invitation back. The link stops working at once. |
| `POST /api/settings/api-keys/holders/{holder_id}/access` | `scopes`, `sites`?, `valid_to`? | Setup admin | Decide what the keys may do that a holder makes, and where. Without rights they only get yes or no. The holder gets a mail. |
| `POST /api/settings/api-keys/registration` | `on` | Setup admin | Let people register by themselves, or stop it. Who has registered keeps their keys. For admins of every site. |
| `POST /api/settings/api-keys/holders/{holder_id}/passkey` |  | Setup admin | Send a holder who has lost their passkey a link to register a new one. It works once, for a day. |
| `POST /api/settings/api-keys/holders/{holder_id}/remove` |  | Setup admin | Revoke every key a person has, and delete their name, address and passkeys. |
| `GET /api/settings/backup` |  | Setup admin of every site | Everything the page shows. Never a key. |
| `POST /api/settings/backup/key` |  | Setup admin of every site, fresh passkey | Make a recovery key. This answer is the only time it is shown. |
| `POST /api/settings/backup/key/confirm` | `recovery_key` | Setup admin of every site | The maker shows that the key is saved. |
| `POST /api/settings/backup/key/approve` | `key_id` | Setup admin of every site, fresh passkey | A second admin approves the key. |
| `POST /api/settings/backup/key/drop` |  | Setup admin of every site | Say no to a key that waits. |
| `POST /api/settings/backup/plan` | `scope`, `on`, `every`, `at`, `weekday`, `keep_days` | Setup admin of every site | Save a schedule. |
| `POST /api/settings/backup/run` | `scope` | Setup admin of every site | Make a backup now. |
| `GET /api/settings/backup/files/{file_id}` |  | Setup admin of every site | The encrypted file, to keep a copy somewhere else. |
| `POST /api/settings/backup/test` | `recovery_key`, `file`, `accounts_too`? | Setup admin of every site | Open a backup with the recovery key and say what a restore would do. Changes nothing. |
| `POST /api/settings/backup/restore` | `file`, `reason`, `accounts_too`? | Setup admin of every site, fresh passkey | Ask for a restore. Another admin carries it out. |
| `POST /api/settings/backup/restore/{request_id}/drop` |  | Setup admin of every site | Say no to a restore. |
| `POST /api/settings/backup/restore/{request_id}/run` | `recovery_key` | Setup admin of every site, fresh passkey | Carry out a restore that somebody else asked for. Everybody is signed out afterwards, this admin too. |
| `POST /api/settings/branding` | `company`, `scale`, `card_style` | Setup admin of every site | Change the company name, the scale and the card style. |
| `POST /api/settings/branding/logo` | `image` | Setup admin of every site | Replace the logo. The file is decoded and encoded again, see branding.py. |
| `POST /api/settings/branding/logo/delete` |  | Setup admin of every site | Remove the logo. The company name is shown instead. |
| `GET /api/settings/emergency` |  | Setup admin of every site | Everything the page shows. |
| `GET /api/settings/emergency/people` | `q` (query) | Setup admin of every site | Employees who can be responsible for the account, by name. |
| `POST /api/settings/emergency/later` |  | Setup admin of every site | "Not now" at the first set-up. |
| `POST /api/settings/emergency/pair/options` | `person_id`?, `second`? | Setup admin of every site, fresh passkey | Start registering one of the two keys. The first one starts the pair from the beginning. |
| `POST /api/settings/emergency/pair/verify` | `credential`, `place` | Setup admin of every site, fresh passkey | Take one key. After the second one the pair is saved, and waits for another admin. |
| `POST /api/settings/emergency/pair/{pair_id}/confirm` |  | Setup admin of every site, fresh passkey | A second admin confirms a pair. |
| `POST /api/settings/emergency/pair/{pair_id}/remove` |  | Setup admin of every site, fresh passkey | Take a pair away. An open emergency session ends. |
| `POST /api/settings/emergency/close` |  | Setup admin of every site, fresh passkey | Close the account and sign it out. |
| `POST /api/settings/emergency/person` | `person_id` | Setup admin of every site, fresh passkey | Choose another responsible person. |
| `POST /api/settings/emergency/test/options` |  | Setup admin of every site | Start a test of one key. It signs nobody in. |
| `POST /api/settings/emergency/test/verify` | `credential` | Setup admin of every site | The key and its PIN work. Says which key it was. |
| `GET /api/settings/quick-screens` |  | Setup admin | The screens at the admin's sites, and who can be chosen at each site. |
| `POST /api/settings/quick-screens` | `name`, `site`, `people` | Setup admin | Add a screen. |
| `POST /api/settings/quick-screens/{screen_id}` | `name`, `site`, `people` | Setup admin | Change the name and the people. |
| `POST /api/settings/quick-screens/{screen_id}/connect` |  | Setup admin | Make the computer that this is called from show the screen. |
| `POST /api/settings/quick-screens/{screen_id}/disconnect` |  | Setup admin | The connected computer goes back to the ordinary sign-in page. |
| `POST /api/settings/quick-screens/{screen_id}/delete` |  | Setup admin | Remove a screen. |
| `GET /api/settings` |  | Setup admin | The data behind most of the settings pages, in one answer. |
| `POST /api/settings/sites` | `name`, `code` | Setup admin of every site | Add a site. |
| `POST /api/settings/places` | `name`, `parent`, `kind`, `zone`? | Setup admin | Add a building, a room or another place at a site. |
| `POST /api/settings/zones` | `name`, `site`?, `card`?, `mfa`?, `issuers`? | Setup admin | Add a zone for one site, or a shared one. |
| `POST /api/settings/zones/remove` | `name` | Setup admin | Remove a site's own zone that nothing uses. |
| `GET /api/settings/site-policy` | `site` (query) | Setup admin | What applies at a site, the default, and which settings the site has of its own. |
| `POST /api/settings/site-policy` | `site`, `second_approver_cards`?, `second_approver_access`?, `second_approver_guests`?, `issuer_enrolment`?, `issuer_guests`?, `host_preregister`?, `guest_scan`?, `issuing_schedule`?, `guest_max_days`?, `issuer_zones`? | Setup admin | Change settings for one site. An admin of the site can only make them stricter. |
| `POST /api/settings/off-requests/{rid}` | `ok` | Setup admin | Answer another admin's question to turn off a second approver, or take back one's own. |
| `GET /api/settings/permits` |  | Setup admin | Driver permit levels per site and company. An admin of some sites sees those sites. |
| `POST /api/settings/permits/{owner}` | `levels` | Setup admin | Set the driver permit levels of one owner. |
| `GET /api/settings/org-agreements` |  | Setup admin of every site | The own company and every partner: the agreement, how many people it covers, and its history. |
| `POST /api/settings/org-agreements/{org}` | `version`, `lang`, `gdpr`, `nis`, `may_sign`, `name`, `title`, `reference`? | Setup admin of every site | Record that an organisation has accepted: 'own' or a partner's id. |
| `POST /api/settings/org-agreements/{org}/end` |  | Setup admin of every site | End an agreement. |
| `GET /api/settings/directories` |  | Setup admin of every site | Entra ID tenant and AD domain per organisation (own company and partners). People inherit them. |
| `POST /api/settings/directories/{org}` | `tenant_id`?, `ad_domain`? | Setup admin of every site | Set tenant ID and AD domain. org is 'own' or a partner's id. |
| `GET /api/settings/database` |  | Setup admin of every site | Read only: the connection comes from the server's environment, never from a browser. |
| `POST /api/settings/database/test` |  | Setup admin of every site | Connect as both logins and check TLS and roles. Logged. |
| `GET /api/settings/smtp` | `site`? (query) | Setup admin | The default e-mail settings, or a site's. The password is never included, only whether there is one. |
| `GET /api/settings/smtp/sites` |  | Setup admin | The admin's sites, and whether each has a mail server of its own. |
| `POST /api/settings/smtp` | `site`?, `host`?, `port`?, `security`?, `username`?, `password`?, `clear_password`?, `from_addr`?, `from_name`? | Setup admin | Save the default e-mail settings, or a site's own. |
| `POST /api/settings/smtp/use-default` | `site` | Setup admin | Delete a site's own mail server, so that it uses the default. |
| `POST /api/settings/smtp/test` | `to`?, `site`? | Setup admin | Connect to the mail server, and send a test mail if there is an address. Logged, without the address. |
| `GET /api/settings/consent-mail` |  | Setup admin of every site | The address and mailbox for consent by reply. The password is never included. |
| `POST /api/settings/consent-mail` | `enabled`?, `address`?, `host`?, `port`?, `security`?, `username`?, `password`?, `valid_days`? | Setup admin of every site | Save the address and mailbox, and turn the option on or off. |
| `POST /api/settings/consent-mail/test` |  | Setup admin of every site | Connect to the saved mailbox and count its mail. Nothing is read or deleted. |
| `POST /api/settings/consent-mail/check` |  | Setup admin of every site | Read the replies now, instead of waiting for the next time. |
| `GET /api/settings/mail-log` |  | Setup admin | Sent e-mail: what kind, when and how it went. No names, addresses or text, so nothing here is personal data. |
| `GET /api/settings/install-check` | `live`? (query) | Setup admin of every site | Pass / warn / fail / info for each part. live=true also connects to the database and the SMTP server. |
| `POST /api/settings/doors/{door_id}` | `min_factors`, `max_offline_hours` | Setup admin | Change one door. High security keeps at least two factors and at most one hour offline. |
| `GET /api/settings/admin-candidates` | `q` (query) | Setup admin | Employees who can get an admin account from this admin, by name. |
| `POST /api/settings/admin-rights` | `username`, `person_id`?, `role`, `setup`?, `sites`, `days` | Setup admin | Give someone admin rights, or change them. Anything new or wider waits for a second person. |
| `POST /api/settings/admin-rights/{right_id}/confirm` |  | Setup admin | Confirm an admin right that someone else gave. |
| `POST /api/settings/admin-rights/{right_id}/end` |  | Setup admin | Take an admin right away. The account is closed and signed out at once. |
| `POST /api/settings/emergency/{sid}/review` |  | Setup admin of every site | Mark an emergency sign-in as reviewed. |
| `POST /api/settings/policy` | `user_idle`, `user_max`, `admin_idle`, `admin_max`, `offline_default_hours`, `offline_high_security_hours`, `totp_allowed_for_users`, `second_approver_cards`?, `second_approver_access`?, `issuer_enrolment`?, `issuer_guests`?, `second_approver_guests`?, `guest_max_days`?, `host_preregister`?, `guest_scan`?, `issuing_schedule`?, `week_start`?, `consent_gdpr`?, `consent_ssl`?, `issuer_zones`?, `log_retention_months`? | Setup admin of every site | Save the default security policy. A site can have some settings of its own, see /site-policy. Time limits apply to new sign-ins. Turning off a second approver only asks another admin, so the answer still says that it is on. |
| `GET /api/settings/site-servers` |  | Setup admin of every site | What the first step needs, and the servers that are on their way in. |
| `GET /api/settings/site-servers/{attach_id}` |  | Setup admin of every site | One attach, also when it is finished or stopped. The page asks every few seconds. |
| `GET /api/settings/site-servers/{attach_id}/script` |  | Setup admin of every site | The set-up script, filled in for this server. It holds no secret: the code is asked for when it runs. |
| `POST /api/settings/site-servers` | `site`, `node` | Setup admin of every site, fresh passkey | Make a code. This answer is the only time it is shown. |
| `POST /api/settings/site-servers/{attach_id}/confirm` | `number` | Setup admin of every site | The admin who started shows that it is the right server. |
| `POST /api/settings/site-servers/{attach_id}/approve` |  | Setup admin of every site, fresh passkey | Another admin lets the server in. |
| `POST /api/settings/site-servers/{attach_id}/drop` |  | Setup admin of every site | Stop. |
| `POST /api/settings/site-servers/{attach_id}/pretend` | `code` | Setup admin of every site | Demo only: SISAL plays the site server too, so that the wizard can be tried without one. Gives what would be on its screen. |
| `POST /api/settings/site-outage` | `site`, `hours`, `reason`? | Setup admin | A planned outage. |
| `POST /api/settings/site-let-in` | `site`, `reason` | Setup admin of every site, fresh passkey | Let a server that was away for long in again. Needs a passkey proven in the last five minutes. |
| `POST /api/settings/site-plug` | `node`, `online` | Setup admin | Demo only: pull out the network cable of a pretend site server, or put it back. |
| `GET /api/settings/site-alarm` | `site`? (query) | Setup admin | Who gets the alarm about a site, or about every site. |
| `POST /api/settings/site-alarm` | `site`?, `enabled`, `recipients`, `after`, `cards`, `back` | Setup admin | Turn it on or off, and choose who gets it and about what. |
| `POST /api/settings/site-alarm/test` | `site`? | Setup admin | Send a test to the saved addresses, also when the alarm is off. |

## Other systems

Described in [API.md](API.md). Code: [`sisal_web/views/verify.py`](../sisal_web/views/verify.py).

| Address | Send | Who | What |
|---|---|---|---|
| `POST /api/verify/v1/active` | `qr`?, `credential`? | Any key | Is this card active? The answer is only yes or no, also for a card that does not exist, and every key may ask. This is the only address here that nginx also serves on the public host. |
| `POST /api/verify/v1/card` | `qr`?, `credential`?, `door`? | Key with `verify` | Check one card. See the module text for the answer. |
| `POST /api/verify/v1/permit-clearance` | `person`, `owner`, `level`, `cleared`?, `valid_to`? | Key with `permit_clearance` | For a training system: the person passed (or lost) a driver permit level. Needs a key with the 'permit_clearance' scope. Logged as api:&lt;system name>. A lost level ends the permits that show it. |
| `GET /api/verify/v1/guests` | `site`? (query) | Key with `guests` | Everyone who is here or expected, whom they visit and their vehicle. The status values are those of DemoRepo.visit_status(). |
| `POST /api/verify/v1/vehicle` | `plate`, `site`? | Key with `vehicles` or `guests` | For a barrier or a parking attendant: does this car belong to a guest? parking_allowed = the guest is here and may park. expected_today = pre-registered, but not at the desk yet. No names. An unknown car gets the same shape with both false. |

## Site servers

Admin host. Described in [API.md](API.md#site-servers). Code: [`sisal_web/views/site_link.py`](../sisal_web/views/site_link.py).

| Address | Send | Who | What |
|---|---|---|---|
| `POST /api/site/v1/hello` | `message`, `signature`, `public` | The signature | The first call of a new server. |
| `POST /api/site/v1/report` | `message`, `signature` | The signature | The facts, and back come the checks. |
| `POST /api/site/v1/state` | `message`, `signature` | The signature | Is it approved yet? |
| `POST /api/site/v1/package` | `message`, `signature` | The signature | What is new for the site. |
| `POST /api/site/v1/synced` | `message`, `signature` | The signature | The site shows what it has. |
| `POST /api/site/v1/visits` | `message`, `signature` | The signature | Visitor cards that the site handed out while it could not reach SISAL (site_visits.py). |

## The site's own admin pages

Another program, on the server at each site ([SITE_ADMIN.md](SITE_ADMIN.md)). Code: [`sisal_siteadmin/`](../sisal_siteadmin/).

| Address | Send | Who | What |
|---|---|---|---|
| `GET /api/auth/me` |  |  | What the pages need to choose what to show. |
| `POST /api/auth/passkey/options` |  |  | A challenge for any passkey of this site. The browser shows which ones it has. |
| `POST /api/auth/passkey/verify` | `credential`, `name`? |  | Check the answer and sign in. Every refusal says the same, and the log says why. |
| `POST /api/auth/logout` |  |  | End the session here and delete the cookie. |
| `POST /api/auth/enrol` | `username`, `code` |  | Redeem a code. The session may register one passkey, and see nothing. |
| `POST /api/auth/passkey/register/options` |  |  | A challenge to register a passkey for this host name. |
| `POST /api/auth/passkey/register/verify` | `credential`, `name`? |  | Save the passkey instead of the older one, end every session of the person, and let them sign in with it. |
| `GET /api/site/status` |  | Site staff | The connection to central, when doors stop without it, and how much the site knows. |
| `POST /api/site/sync` |  | Site staff | Ask the site program to call central now. The answer comes on the status page. |
| `POST /api/site/card` | `text` | Site staff | Is this card in use at the site, and where was it used last? Each look-up is logged. |
| `GET /api/site/visits` |  | Site staff | The visitor cards of the site, who has them, and whether one may be handed out now. The database decides again when it is done. |
| `POST /api/site/visits` | `card`, `name`, `host`, `informed` | Site staff | Tie a visitor card to a visitor. Only while central cannot be reached. |
| `POST /api/site/visits/{ref}/approve` |  | Site staff | The second person. |
| `POST /api/site/visits/{ref}/end` | `returned` | Site staff | The card stops at once. |
| `GET /api/site/stops` |  | Site staff | Everything stopped at this site, the newest first. What central stopped is not here. |
| `POST /api/site/stops` | `card`, `kind`, `reason` | Site staff | Counts at the next door. A person only by an admin. |
| `POST /api/site/stops/lift` | `kind`, `ref`, `reason` | Site admin | Take back a stop that was made here. It gives no access that central has not given. |
| `GET /api/site/events` | `before`? (query), `refused`? (query) | Site admin | What the doors answered, the newest first. refused leaves out everything that opened. |
| `GET /api/site/log` | `before`? (query) | Site admin | What staff did at this site, the newest first. |
| `GET /api/site/staff` |  | Site admin | Who may sign in here. Central decides, so nothing on the list can be changed at the site. |
| `POST /api/site/staff/{ref}/code` | `id_check` | Site admin | A one-time code for a passkey here. Shown once; only its hash is stored. |
