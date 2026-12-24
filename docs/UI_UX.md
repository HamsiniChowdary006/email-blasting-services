# UI/UX Design Specifications: Claims Mailer

Companion to `PRD.md` (what) and `ARCHITECTURE.md` (how). This document defines screens, behavior, copy and visual rules. Feature IDs (F-xx) refer to the PRD.

## 1. Principles

- One person, one job: upload a list, check it, schedule it. Nothing else competes for attention.
- The three-step flow from the original sketch is preserved: Login, Template and Upload, Review and Schedule.
- The client is not technical. Every error says what happened, what it means, and what to do next, in plain words.
- The screen never implies something is instant when it is not. Sending is spread over the day, and the UI says so in the places where it matters.
- No decoration that needs external assets. No external fonts, scripts or images. System font stack only.
- Dangerous or irreversible actions need a confirmation that restates the consequence.

## 2. Visual system

Design plan (revised 2026-12-20, owner direction: professional, not
playful). Subject: a business email product a small business trusts with
its customer list and domain reputation. Audience: non-technical owners.
Primary job: make sending feel controlled, compliant and auditable.
Point of view: the dispatch ledger — calm paper-white surfaces, ink
typography, tabular numbers, and color spent only where it encodes
state. Boldness is spent in one place: the oversized tabular count of
today's sends on the dashboard. Everything else is quiet.

- **Palette tokens (light, always the default on first open whatever the
  OS setting; dark is opt-in via the sidebar toggle, persisted):**
  paper `#f6f7f9`, surface `#ffffff`, ink `#17233b`, muted slate
  `#52607a`, hairline `#d0d5dd`, primary indigo `#3538cd` (actions and
  current step only), success `#067647`, warning `#b54708`, danger
  `#b42318`, with matching pale tints for banners and badges. No color
  cycling for decoration; a colored edge or badge always means a state.
- **Type:** system UI stack (offline, no external fonts), one family.
  Scale: display 42px/750 tight tracking, section 24px, body 16px/1.55,
  small 14px. Line length capped near 68ch. Counts, times and table
  figures use tabular numerals. Sentence case everywhere; no all-caps
  eyebrow labels. Numbered markers only for the real two-step sequence.
- **Layout:** signed-in screens use a left sidebar shell (252px,
  brand, grouped navigation, utilities pinned at the bottom) with the
  content column (1040px) to its right (see section 3); signed-out
  screens keep a slim top bar over a centered column (960px);
  setup and sign-in pair the main card with
  a quiet fact rail (daily cap, verification lock, compliance) so no
  screen is one sparse card. Dashboard is dense where useful: today's
  count and campaign state first, ledger-style tables below.
- **Shape and depth:** radius by hierarchy — 14px cards, 10px inputs,
  pill buttons and badges (actions and states). 1px hairline borders,
  one subtle shadow. No identical-card kit: hero, fact rail, status
  rows and tables each have their own treatment.
- **Motion:** sparing. Buttons answer presses; nothing animates on
  load. `prefers-reduced-motion` disables transitions.
- **Copy:** plain user language, active voice, buttons say what happens
  ("Send me a code", "Pause sending"), errors say what to fix, empty
  states invite the next action.
- **Accessibility floor:** responsive from 360px through tablet to desktop (section 3), visible focus rings,
  every text/background pair at least 4.5:1, status never by color
  alone (label plus badge), axe zero serious/critical.

## 3. Navigation and structure

Signed-in navigation is a left sidebar, not a top bar (owner
direction 2026-12-20, after the grouped top bar left utilities
dropped onto a second line). Eight destinations plus two utilities
cannot sit on one header row without wrapping or crowding; a sidebar
gives each group its own labelled section, keeps alignment on one
vertical grid, and pins utilities where they cannot collide with
navigation. Signed-out screens have nothing to navigate, so they keep
a slim top bar (brand and theme toggle) over the centered column.
There is no numbered step headline anywhere in the chrome; the
two-step sequence is indicated inside the pages where it encodes
progress.

```
+--------------+-------------------------------------------+
| Claims Mailer|  Content column                           |
|              |                                           |
| Sending      |                                           |
|   Dashboard  |                                           |
|   Template & |                                           |
|   Review &   |                                           |
| Oversight    |                                           |
|   Suppression|                                           |
|   Status     |                                           |
| Setup        |                                           |
|   Settings   |                                           |
|   SES setup  |                                           |
|   Account    |                                           |
|--------------|                                           |
| Dark mode    |                                           |
| Sign out     |                                           |
+--------------+-------------------------------------------+
```

- Groups carry quiet sentence-case labels: the sending work
  (Dashboard, Template & list, Review & schedule), oversight
  (Suppression list, Status), setup (Settings, SES setup, Account).
  Review & schedule is disabled until a draft exists.
- The current page is marked with `aria-current="page"`, indigo text,
  a pale indigo background and an inset bar, never by color alone.
- Theme toggle and Sign out are quiet utility rows pinned at the
  sidebar bottom under a hairline divider, separated from navigation.
- `/admin` is not linked anywhere in the client navigation. The
  service admin uses the same sidebar shell on navy.

Responsive behavior (owner direction 2026-12-20): the design adapts
to device width on every screen, including the download site.

- Desktop (above 1024px): sidebar shell as above, sticky full height.
- Tablet and phone (1024px and below): the sidebar becomes a top
  band — brand row, then one horizontally scrolling navigation row
  (groups separated by hairline dividers, labels hidden), then the
  utilities row. Nothing wraps into a second ragged line.
- Phone (640px and below): tighter padding, cards stack in one
  column, hero and fact rail stack (860px), tables scroll
  horizontally inside their own region, and every nav link, utility
  and button is at least 44px tall. No screen scrolls horizontally
  as a page.

## 4. Screens

### 4.1 Sign in (F-01)

```
+--------------------------------------------+
|  Claims Mailer                             |
|                                            |
|  Sign in                                   |
|  Email  [______________________]           |
|  [ Send me a code ]                        |
+--------------------------------------------+
        then, same page after submit:
|  Enter the 6-digit code we emailed you     |
|  Code   [______]   [ Sign in ]             |
|  Didn't get it? Send a new code (in 30s)   |
```

- Always responds "If that address is allowed, a code is on its way" so the screen does not reveal who is allowed.
- Code field: numeric keypad on mobile, auto-submit disabled, paste allowed.
- Wrong code: "That code didn't work. N tries left." After the limit: "Too many tries. Try again in 15 minutes."
- Suspended license: "This account is currently unavailable. Contact your developer." (no other detail.)

### 4.2 Step 1: Template and list (F-02, F-03)

```
Step 1 of 2: Your message and your list

Subject   [__________________________________]
Message   [ multi-line plain text box           ]
          [ Hello {{first_name}},               ]
          [ ...                                 ]
          Placeholders: {{first_name}} {{last_name}} {{company}}   [Reset to default]
          Always added automatically below your message:
          +-------------------------------------------------+
          | Unsubscribe link and postal address (locked)    |
          +-------------------------------------------------+
                                                  [ Save message ]

Your list
  [ Choose a CSV or Excel file ]   Required column: email.
  Optional: first_name, last_name, company, list_type (cold or opt_in). Up to 500 people.
  [ Download example file ]
```

States:
- **Empty list:** upload control only.
- **Uploading/parsing:** progress text, controls disabled.
- **Report (after parsing),** shown as a summary card plus expandable detail:
  - "487 people will be emailed."
  - "13 skipped: 6 invalid addresses, 4 duplicates, 3 previously unsubscribed."
  - "Download the list of skipped rows" (CSV with a reason per row).
  - Counts split by list type.
  - Primary button: "Continue to review". Secondary: "Choose a different file".
- **Too many rows:** "This file has 612 valid addresses. The limit is 500. Split the file and upload it again." Nothing is imported.
- **Wrong format or missing email column:** names what was found and what is required.
- **Template error:** unknown placeholder is highlighted: "{{firstname}} isn't a known placeholder. Did you mean {{first_name}}?"
- The locked footer block cannot be focused for editing; it is a labelled read-only region.

### 4.3 Step 2: Review and schedule (F-04, F-15)

```
Step 2 of 2: Review and schedule

Preview (as the first recipient will see it)
+----------------------------------------------------+
| From:     Claims Mailer <...>                      |
| Reply-to: Delivery@claimsarb.org                   |
| To:       jane@example.com                         |
| Subject:  ...                                      |
| ---                                                |
| message body with placeholders filled in           |
| ---                                                |
| unsubscribe link and postal address                |
+----------------------------------------------------+

What will happen
  487 emails will be sent individually, spread between 8:00 AM and 6:00 PM (Eastern).
  Today: 212 emails starting around 2:40 PM.   Tomorrow: 275 emails.
  (Today's limit and the new-domain warm-up decide how many go each day.)

  [ Back ]                             [ Schedule 487 emails ]
```

- The primary button opens a confirmation dialog: "Schedule 487 emails? They will go out over today and tomorrow. You can pause or cancel any time, but you can't edit them." Buttons: "Schedule" and "Go back".
- If the plan spans days, the day-by-day breakdown is shown as a small table.
- If configuration is not ready (SES identity unverified, sandbox, missing DNS), the primary button is disabled and a banner explains the exact problem and the next step.
- After confirm: redirect to the dashboard with a success message.

### 4.4 Dashboard (F-05, F-08, F-09, F-13)

```
Status banner (only when relevant: paused, auto-paused, license, configuration)

Today                       Overall (current campaign)
  Sent       132 / 212        Scheduled   275
  Next send  2:51 PM          Failed        2   [View]
  [ Pause sending ]           Needs review  1   [Resolve]

Schedule (today)   timeline bar of batches with sent portion filled; list of next 10 times

Recent activity   table: time, recipient (masked), status
```

- Progress updates via periodic partial refresh (a small local polling script, every 15 seconds, no external assets) inside an `aria-live="polite"` region.
- **Pause:** one click, confirms. Banner "Sending is paused. Nothing will be sent until you resume." Resume text: "Resume sending. The remaining emails will be spread over the rest of the available time."
- **Auto-pause banner (F-13):** "Sending was paused automatically because too many emails bounced (or were reported as spam). Check your list, then press Resume if you want to continue." Resume requires a confirmation.
- **Needs review (F-09):** each item shows the recipient and the question "We're not sure this email went out." Actions: "It was sent" or "Send it again".
- **Failed:** list with plain reasons ("Address doesn't exist", "Mailbox full").
- **Cancel campaign:** secondary, in the campaign card, confirms, stops all pending sends.
- **Empty dashboard:** "Nothing scheduled. Start with step 1."

### 4.5 Unsubscribe page (recipient, F-06)

Public, no login, minimal, mobile-first, same system font.

```
Unsubscribe
You are about to stop receiving emails from <Company> at <masked email>.
[ Confirm unsubscribe ]
```
After confirm: "You've been unsubscribed. You won't receive more emails from us." Repeat visits show the same success message. Invalid or tampered link: "This link isn't valid." with no further detail. The GET never changes state; only the button (POST) does.

### 4.6 Suppression list (F-07)

Searchable table: address, reason (Unsubscribed, Bounced, Reported as spam, Manual), date. Export button. A short explanation: "These addresses will never be emailed. This list can't be edited here." No delete controls.

### 4.7 Status and Diagnostics (F-11)

Status page: green or red checklist items in words: Configuration valid, Sender verified, Sending approved by the email provider, Authentication records found, Background sender running, Last backup time. Each failing item has a one-line fix. Diagnostics: one button "Download diagnostics file" with a note that it contains no recipient addresses.

### 4.8 Developer admin (F-10, hidden)

Separate sign-in (password plus authenticator code). Content: license status, one large switch "Suspend client access" with a confirmation that restates the effect, audit log table, diagnostics download. Visually distinct (different header color) so it is never mistaken for the client app. Never linked from the client interface.

### 4.9 SES setup wizard (desktop pivot D6)

Six steps, one screen each, reachable from the top-bar SES setup link: choose region, verify the sending subdomain, verify test inboxes, request production access, enter IAM credentials, simulator test. A step list shows every step with a text badge (Done, Needs attention, Not started) derived from live SES checks where SES can answer; the current step shows a plain-language headline and the exact fix. Leaving and returning resumes at the saved step. DNS records, the production-access use-case text and the IAM policy each have copy buttons. The secret field is never prefilled and a saved secret is reported only as stored or missing. In fake-gateway test mode a banner says the checks are simulated. Every state-changing form carries CSRF protection and requires sign-in.

### 4.10 Account verification and identity check (desktop pivot F-17, F-18)

The signup form requires ticking agreement to the terms of use, privacy
notice and sending rules (linked to the download site pages, opened in a
new tab); the server refuses signup without it. The Account page shows
exactly one verification state at a time. When
an identity check is the next step, a card explains that a secure
check opens with the verification partner (Didit), that a government
ID and camera are needed, and offers "Start identity check". Starting
creates the session through the account service and shows "Open
identity check", which opens the hosted check in a new tab; the
Account page stays open and polls the account service every 10
seconds, reloading itself when the next step changes or the account
is approved. Grey-zone accounts see the document upload card as well.
When there is no step for the user (check running, documents under
check, or any state the service does not expose), the page shows only
a generic "Verification in progress" card saying there is nothing to
do right now; it never shows attempt counts, scores, or who is
checking. Sending stays off in every state except approved.

## 5. Copy rules

- Plain language, second person, no jargon (say "bounced" only with an explanation, prefer "couldn't be delivered").
- Every error: what happened, why it matters, what to do.
- Numbers are always specific ("487 people"), never vague.
- Times shown in the configured send time zone, with the zone name.
- Confirmations restate the consequence and name the button action ("Schedule 487 emails").

## 6. Interaction states checklist (every screen)

Empty, loading, success, partial success, validation error, system error (with reference id), disabled (with reason), session expired (returns to sign in, then back to where they were), license suspended.

## 7. Verification

Each screen and state above is captured as a screenshot by the verification driver (`tools/driver`) in light and dark themes at 360px and 1280px widths. A reviewer agent compares screenshots to this document. An automated accessibility scan (axe-core through Playwright) must report zero serious violations.
