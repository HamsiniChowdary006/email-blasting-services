# Product Requirements Document: Claims Mailer

Status: v3, desktop pivot (accepted 2026-12-16, ADR-13). Companion docs: `ARCHITECTURE.md` (how), `UI_UX.md` (look and behavior), `AGENTS.md` (rules for coding agents). Sections describing the single-client hosted delivery are marked superseded and kept for history; the compliance invariants and F-01 to F-15 behavior remain in force.

## 1. Summary

A standard product anyone can use: a Windows desktop application, downloadable only from our domain, that lets a verified business send up to 300 individual, personalized emails per day from its own domain through its own AWS SES account, spread across the working day so the mail looks like normal human sending. Accounts are verified automatically (with manual document review for grey-zone cases) so scammers cannot use it, and users are restricted from impersonating any government or private organization. Users never see the codebase; the repository is private before any download goes live. Deliverable before 24 December 2026.

Superseded (v2): a private application for one client, delivered once as a hosted service. That model, its one-time-sale delivery constraint and its client-specific context below are history, not current requirements, except where a section is explicitly carried forward.

## 1a. Scope for first delivery

The first delivery is the smallest app that can safely send real mail. Everything else is v1.1 and is built only after the first real campaign has gone out cleanly.

| Tier | Features |
|------|----------|
| v1 (build now) | F-01 login, F-02 template, F-03 upload, F-04 review and schedule, F-05 paced delivery, F-15 cap and ramp, F-06 unsubscribe, F-07 suppression list view, F-08 pause and resume, F-09 needs-review, F-10 admin suspend (password only), retries |
| v1.1 (after first real send) | F-12 bounce and complaint handling, F-11 diagnostics export, F-14 daily backups, TOTP for admin, security addendum, mutation testing, final audit |

Consequence of deferring F-12: bounce and complaint events are not ingested automatically in v1, so the developer checks the SES console bounce and complaint rates after every campaign, keeps the ramp on (D3), and keeps early campaigns small. The `/events/ses` route does not exist in v1. The F-13 auto-pause guard was pulled into v1 on 2026-12-19 (ADR-21) and acts on recorded outcomes.

## 2. User and context

- **Client user:** one person. Sends from the company domain (claimsarb.org). Not technical. Uploads a recipient list, reviews, schedules.
- **Developer:** the builder. Needs a hidden admin area to suspend the client's access if payment is not made.
- **Recipients:** US-based. A mix of cold leads and opted-in contacts.
- **Region:** United States. CAN-SPAM applies.
- **Delivery model:** one-time sale, no subscription, no bug fixes after handover. This is the dominant constraint: every design choice favors fewer moving parts, explicit failure behavior, and exhaustive pre-delivery verification.

## 3. Goals

- G1. Send each email individually (never CC/BCC), personalized per recipient.
- G2. Maximize the chance mail lands in the inbox, within what is honestly achievable: pacing, authentication, clean lists, plain content, automatic suppression.
- G3. Stay legally compliant for US commercial email by construction (the client cannot send a non-compliant email even if he tries).
- G4. Zero routine maintenance: no scheduled chores for the developer, no manual restarts, self-diagnosing.
- G5. Only the client can use it, and the developer can revoke access.
- G6. Lowest possible running cost.

## 4. Non-goals

- Open/click tracking, analytics dashboards, A/B testing, automation sequences, multiple users, multiple sender identities, attachments, rich visual template editor, contact CRM, payments inside the app.
- A guarantee of primary-inbox placement. No tool can promise it, and promotional mail may be filed under Gmail's Promotions tab. The client is told this in the handover document.

## 5. Functional requirements

IDs are used by tests and the feature map. Defaults and numbers live in `ARCHITECTURE.md` section 11.

### Access
- **F-01 Login with one-time code.** Only allow-listed client emails can log in. A 6-digit code is emailed; it expires, allows limited attempts, then locks out temporarily. Sessions expire on idle and on absolute age.
- **F-10 Developer admin.** [v1] Separate hidden login (password only in v1; authenticator code added in v1.1). Shows license status, a suspend/restore switch, audit log. Suspending blocks client login and stops all sending immediately.
- **F-11 Diagnostics export [v1.1].** Developer and client can export a redacted diagnostics file (config summary, recent errors, counters) so the developer can debug without server access.

### Core flow (three steps)
- **F-02 Template.** A default template is preloaded. The client can edit subject and plain-text body with placeholders (`{{first_name}}`, `{{last_name}}`, `{{company}}`). Unknown placeholders are rejected with a clear message. The unsubscribe link and the postal address footer are added automatically and cannot be edited or removed.
- **F-03 Upload list.** CSV or XLSX. Requires an `email` column; optional `first_name`, `last_name`, `company`, `list_type` (`cold` or `opt_in`, default `cold`). The app normalizes and validates addresses, removes duplicates, removes suppressed addresses, enforces the 500-recipient limit, and shows a precise report of what was kept and dropped and why. A file with more than 500 valid rows is rejected, not truncated.
- **F-04 Review and schedule.** Shows a rendered preview using the first recipient, the recipient count, and the planned time span. One confirmation button schedules the campaign. After confirmation, the campaign cannot be edited; it can be paused or cancelled.

### Sending behavior
- **F-05 Paced delivery.** Each day's recipients are split into batches of random size; each batch gets a share of the sending window proportional to its size; emails inside a batch go out at random moments inside that share. The exact rules are in `ARCHITECTURE.md` section 6.
- **F-15 Daily cap and ramp.** At most 300 emails per day across all campaigns. If a campaign does not fit today, the rest rolls to the next sending day automatically. A new sending domain needs a warm-up, so the daily cap ramps up over the first sending days (developer-configurable, can be turned off).
- **F-08 Pause and resume.** The client can pause everything and resume. Resuming never sends in a burst; the remainder is re-planned.
- **F-09 Needs-review resolution.** If the app cannot be sure whether a send happened (crash mid-send), the recipient is parked as "needs review". The client resolves each as "it was sent" or "send again". The app never guesses.
- **Retries.** Temporary failures retry a limited number of times with backoff. Permanent failures are recorded, not retried.

### Compliance and reputation
- **F-06 Unsubscribe.** Every email has a visible unsubscribe link and standard one-click unsubscribe headers. The recipient's page confirms in one step, no login. Unsubscribed addresses are never emailed again, in any campaign, ever. Suppression is checked at upload and again at the moment of sending.
- **F-07 Suppression list view.** The client can view and export the suppression list. Removing an address is not possible in the app (re-adding requires the developer), to prevent accidental re-mailing. The dashboard also exports every uploaded contact (deduplicated, re-importable CSV) and a campaigns record (status and outcome counts), so the 30-day post-termination export promised in the terms can be exercised in the app; exports and uploads (accepted and rejected) are audit-logged, and audit logs are retained 24 months.
- **F-12 Automatic bounce and complaint handling [v1.1].** Hard bounces and spam complaints reported by the mail provider are added to the suppression list automatically.
- **F-13 Auto-pause guard.** If recorded bounce or complaint rates cross thresholds (bounce above 5%, complaint above 0.1%, after at least 50 outcomes in a rolling 7-day window), sending pauses itself, shows a banner explaining why, and writes an audit entry. Only the client's explicit resume continues it, and the window restarts at that resume (ADR-21).

### Resilience
- **F-14 Backups [v1.1].** The database is backed up automatically each day with a fixed retention; a restore procedure is documented in `RUNBOOK.md`. In v1 the automatic pre-migration backup and a documented manual copy of the database file are the only protection.

### Desktop product, accounts and verification (pivot, ADR-13)
- **F-16 Desktop app and download.** Windows `.exe` installer downloadable only from our domain, with published SHA-256 checksums. The app runs locally (UI on 127.0.0.1 in an embedded window, data in the user's app-data folder) and works through a first-run wizard: create account, verification, SES setup, first template, simulator test send. Unsigned for v1 with SmartScreen guidance; code signing is the first post-launch upgrade.
- **F-17 Account signup and automated verification.** Signup collects name, business name, business email, sending domain and intended use. Automated risk scoring uses email OTP, domain-ownership proof via DNS TXT, business-email/domain match, disposable-email rejection, domain age and live website, and impersonation screening; phone OTP is optional. High risk auto-rejects. With identity verification enabled (ADR-23), every non-rejected account then proves the person through Didit ID plus liveness, at most 3 server-counted attempts; a pass with a matching name completes the person check once email and domain proof are verified, and future logins are email OTP only. No automated check approves an account: approval also needs the admin verification checklist (F-18) signed off. Nobody is pre-approved, including the original client.
- **F-18 Grey-zone document review and hidden human review.** Grey-zone accounts are never approved by automated checks alone. Government ID, business registration, authorisation proof and a sample email are checked manually before any licence is issued. A third failed identity attempt, a duplicate identity (same document or face on another account), a name mismatch, or a provider review result moves the account silently to a hidden human-review queue; the user sees only a generic verification-in-progress state. Admin approve verifies; admin reject permanently bans the identity, which cannot re-register. Every decision is audit-logged.
- **F-18a Activation checklist and notice.** Admin records each account's activation status exactly as Pending, Incomplete, Approved or Not Approved (the applicant still sees only generic verification-in-progress wording). Before Approved, an admin signs off every verification-checklist item with evidence: AWS account name, business-registration match, authorisations including any third-party branding, list source and consent records, sample email, subject line, landing page, signup form, reply-mailbox test, signed declarations, and mismatch correction or authorisation. After Approved, an admin records the Activation Notice; only Approved plus a recorded Activation Notice receives a licence or sends live. The SES production-access wizard step stays locked until then; the sandbox verified-recipient test exception (capped, verified identities only) still applies before SES production access.
- **F-19 Licence gate and suspension.** Only Approved accounts with a recorded Activation Notice receive short-lived signed licence tokens, refreshed online with a maximum 48-hour offline grace. Suspending an account stops its sending within 24 to 48 hours. This supersedes F-10's local suspend switch as the enforcement mechanism (the admin surface moves to the account service).
- **F-20 Bring-your-own SES setup wizard.** Guided checklist: AWS account, region, sending-subdomain verification (DKIM/SPF/DMARC), test inboxes including the sign-in email, production-access request with paste-ready use-case text, least-privilege IAM credentials stored encrypted on the user's machine (DPAPI). The wizard verifies identity, DKIM, sandbox/production status and quota via the SES API where possible, and runs a simulator test send before the first real campaign.
- **F-21 Anti-impersonation guardrails.** Sender address must belong to the account's verified SES domain. From display name and template content are screened against a government, bank and major-brand blocklist unless the verified domain matches that organisation; matches block the campaign and flag the account.
- **F-22 Per-user configuration.** Sender identity, postal address, company name, daily cap and SES credentials are per-account settings entered in the wizard, replacing single-client environment assumptions. The compliance footer remains system-owned and uneditable.

Out of scope by 24 December 2026: payments and subscriptions, silent auto-update (v1 prompts a manual re-download), non-Windows platforms, and automated document KYC beyond the Didit person check in F-17/F-18 (ADR-23). F-12 to F-14 remain post-launch unless a slice explicitly pulls one forward.

## 6. Non-functional requirements

- **Correctness over features.** No email is sent twice. No suppressed address is emailed. No more than the daily cap is sent. These three are enforced in code and proven by property tests.
- **Security.** HTTPS only, secure cookies, CSRF protection on all state-changing requests, rate-limited login, secrets only from environment, no secrets in the repository, hashed one-time codes, constant-time comparisons, strict input size limits on uploads.
- **Privacy.** Recipient personal data is kept for a limited period (see `ARCHITECTURE.md` section 11); only the suppression list is kept indefinitely. Logs mask email addresses.
- **Reliability.** Survives restart at any moment without losing, duplicating, or bursting scheduled mail. Missed slots are re-planned, never flushed all at once.
- **Operability.** Single process, single database file, one health endpoint, structured logs, a clear on-screen status for every failure mode.
- **Accessibility and usability.** Keyboard operable, readable contrast, plain-language errors. Details in `UI_UX.md`.
- **Dependencies.** Minimal, pinned, and listed in an allow-list; adding one requires a recorded decision.

## 7. Constraints and assumptions

- Sending goes through Amazon SES on a separate sending subdomain, so the client's main Zoho mailbox is never used for bulk mail. Replies go to the client's real mailbox via Reply-To.
- The client owns his SES and DNS accounts or grants access to configure them. SES production access must be granted by AWS before real sending.
- Run costs (hosting, SES) are paid by the client; the build assumes roughly $1-2 a month for SES at this volume and a small server.
- Hosting location and the licensing mechanism are deliberately not fixed by this document. The code isolates licensing behind a single interface so either choice works.

## 8. Open decisions (do not guess; ask the client)

| # | Decision | Effect in the build |
|---|----------|---------------------|
| D1 | Time zone for the 8am-6pm window | Required setting; the app refuses to start without it |
| D2 | Postal address and company name for the footer | Required settings; same rule |
| D3 | Ramp-up on a new domain (recommended) or full 300 from day one | Developer setting; default is ramp on |
| D4 | Hosting location and license check mechanism | Isolated behind the license interface; not needed to build |
| D5 | Sending subdomain name | Setting |
| D6 | Whether sending days are Monday to Friday only | Setting; default weekdays |

## 9. Acceptance criteria

- The full three-step flow works end to end against a fake mail provider with a controllable clock, in under a simulated day.
- A stateful property test proves the three invariants above under random inputs, crashes, restarts and unsubscribes. No real recipient is mailed before this test exists and passes.
- A recipient who unsubscribes is excluded from every later send, including when re-uploaded.
- Killing the process at any step and restarting produces no duplicate and no lost email (needs-review covers ambiguous cases).
- Suspending the license stops sending within one scheduler tick and blocks login.
- Acceptance applies to v1 features only; v1.1 features have their own criteria when they are scheduled.
- `make check` passes with zero warnings, and all guardrail canary tests pass.
- A fresh developer can deploy from `RUNBOOK.md` alone.

### Pivot acceptance criteria (slices D2 to D9)
- D2: a fresh install configures sender identity, postal address, cap and SES credentials per user with no single-client values anywhere; `make check` green.
- D3: the `.exe` builds on a GitHub Actions `windows-latest` runner, starts on a clean Windows machine, and bundles templates, static assets and migrations correctly.
- D4: signup with email OTP and domain proof routes a low-risk account to the activation checklist, auto-rejects a high-risk one, and routes a grey-zone account to document review; no licence token exists before Approved plus a recorded Activation Notice.
- D5: the desktop app refuses to send without a valid licence, works offline up to 48 hours, and a suspended account stops sending within 24 to 48 hours.
- D6: the SES wizard walks a new user to a verified identity and a successful simulator send, with plain-language fixes for each failed check.
- D7: a campaign impersonating a government body, bank or major brand from a non-matching domain is blocked and the account flagged; a matching-domain sender is not blocked.
- D8: the download page serves the installer and checksums from our domain only, and the repository is private before the page goes live.
- D9: end to end on a clean Windows machine: download, install, signup, verification, SES sandbox setup, simulator campaign, with driver evidence updated for the new flows.
- The original client passes through the same verification as any other account; there is no pre-approval path in code or operations.

## 10. Risks

| Risk | Mitigation |
|------|-----------|
| Cold-lead complaints damage the new domain's reputation | Ramp, pacing, unsubscribe, plain content. The auto-pause guard (F-13) acts on recorded outcomes; automatic suppression of bounces arrives in v1.1, so until then the developer also watches SES rates manually and keeps early campaigns small |
| Unprocessed bounces push SES reputation down in v1 | Small first campaigns, validated lists, manual SES console check after each campaign, v1.1 follows immediately after the first send |
| AWS declines or delays production access | Handover checklist lists the SES request text; sending is blocked with a clear message until approved |
| Provider API or policy changes after delivery | Out of scope for "no fixes"; stated in the handover document |
| Client edits DNS or credentials and breaks sending | Startup self-check screen explains exactly what is wrong |
| Client bypasses the kill switch by running the code himself | Depends on hosting decision D4; accepted and written into the agreement |

## Appendix A: Feature map (user's point of view)

The verification driver (`tools/driver`) is built from this list. Every feature has a user path and the evidence that it works.

Driver scope: v1 rows only. v1.1 rows are marked and added to the driver when built.

| ID | Feature | User path | Evidence |
|----|---------|-----------|----------|
| F-01 | Login | Open site, enter email, enter code | Screenshot of dashboard, session cookie set |
| F-02 | Edit template | Step 1, edit subject and body, save | Preview shows footer that cannot be removed |
| F-03 | Upload list | Step 1, choose file | Import report with kept and dropped counts |
| F-04 | Review and schedule | Step 2, press schedule, confirm | Campaign status "scheduled", plan summary |
| F-05 | Monitor progress | Dashboard | Counts update as the fake clock advances |
| F-06 | Unsubscribe | Open link from email, confirm | Address appears in suppression list, later send skips it |
| F-07 | View suppression list | Menu, Suppression | List and export file |
| F-08 | Pause and resume | Dashboard, pause, resume | Status changes, no burst after resume |
| F-09 | Resolve needs-review | Dashboard, Needs review | Item moves to sent or back to scheduled |
| F-10 | Admin suspend | Admin login, switch | Client login blocked, sending stopped |
| F-11 [v1.1] | Diagnostics export | Menu, Diagnostics | Redacted file downloads |
| F-12 [v1.1] | Bounce handling | Provider event arrives | Address appears in suppression list |
| F-13 [v1.1] | Auto-pause | Fake high bounce rate | Banner and paused status |
| F-15 | Daily cap rollover | Schedule more than the cap | Remainder planned for next sending day |
