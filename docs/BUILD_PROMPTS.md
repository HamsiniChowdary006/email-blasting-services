# Build Prompts (short form)

Every session starts with the same single line. AGENTS.md already holds the rules, so nothing else is repeated here.

```
Read AGENTS.md, then the docs named below. Do the task, run `make check`, report what changed and what you could not verify.
```

Resume a stopped session: `Run git status and git diff, list what is done and missing for <task>, finish only what is missing.`

Review (use a different agent than the author): `Review branch <b> against main using AGENTS.md. Try to break the invariants with a failing test. Output defects by severity with file, line and the structural fix.`

Repeated mistake: `Defect class: <x>. Make it unwritable by type or structure; else add a check in tools/checks plus a canary; then fix all instances.`

## Done

P0 guardrails, P1 domain values and states, P2 scheduler, P3 SQLite foundation, P3b-1 records and ports, P3b-2 campaign and recipient repositories, P3b-3 suppression, template, app-state and audit repositories, P4 importing (CSV/XLSX readers, skip report, caps), P5 rendering (closed placeholders, mandatory footer and headers), P6 unsubscribe (HMAC tokens, public GET/POST routes), P7a gateways (transactional message path, fake gateway, SES gateway with classified errors), P7b sending (sending engine, worker, stateful invariant test), P9 auth (OTP login, sessions, CSRF, sign-in pages, health endpoint), P10 UI/dashboard/admin (template and upload screens, review and scheduling, live dashboard, suppression list, status page, developer admin with suspend/restore; Slice 3 complete), P12 driver (Playwright verification driver over F-01 to F-10 and F-15 with screenshot and axe evidence in artifacts/), P13 ship hardening (pip-audit in CI with the ADR-12 dependency security bumps, security headers on every response, request size limits, RUNBOOK.md and HANDOVER.md at the repo root; Slice 4 complete except the client-owned real SES send).

## Slice 1: persistence, import, template, unsubscribe (P3b-3, P4, P5, P6)

Docs: ARCHITECTURE sections 5, 9, 10; PRD F-02, F-03, F-06, F-07.
Finish infra/db Suppression, Template, AppState and Audit repositories (skip ProviderEvent until v1.1). Implement application/importing.py with CSV and XLSX readers in infra/files (encodings, delimiters, formula neutralisation, caps, duplicates, suppression filter, reject over 500). Implement domain/rendering.py with a closed placeholder set, plain substitution only (no Jinja for client text), and a RenderedMessage that cannot be built without footer, unsubscribe link and headers. Implement HMAC unsubscribe tokens, application/unsubscribing.py and the public GET (no mutation) and POST routes.
Tests: every repository method; one example test per skip reason; one hypothesis fuzz test for the parsers; one property test that every rendered message has footer and link; token tamper tests.

## Slice 2: sending (P7 without provider events)

Docs: ARCHITECTURE sections 5, 8, 9; AGENTS invariants.
Implement the fake gateway, infra/mail/ses_gateway.py, application/sending.py (atomic claim, suppression and cap re-check, retry, needs_review at startup, re-plan after downtime) and the worker. No SNS or bounce handling.
Tests: one hypothesis stateful test over schedule, tick, crash, restart, unsubscribe, pause asserting the three invariants. This test gates any real send.

## Slice 3: auth, UI, minimal admin (P9, P10, P11 reduced)

Docs: PRD F-01 to F-10, F-15; UI_UX completely; ARCHITECTURE section 16.
Implement OTP login and sessions with CSRF, the three-screen UI plus dashboard (pause, resume, cancel, needs-review), one messages module, and the hidden /admin with password login, suspend switch and audit log. No TOTP, no diagnostics export.
Tests: enumerate every state-changing route and fail if one lacks CSRF or auth; suspension mid-campaign stops sends within one tick.

## Slice 4: prove it and ship (P12, P13 reduced)

Docs: PRD Appendix A (v1 rows); ARCHITECTURE sections 14 to 16.
Build tools/driver (Playwright, fake gateway, fake clock) to run each v1 feature ID and save screenshots to artifacts/. Add pip-audit in CI, security headers, request size limits. Write RUNBOOK.md (SES, SPF, DKIM, DMARC, deploy, manual database copy, suspend, checking SES bounce rates) and a short HANDOVER.md.
Done when a clean clone follows RUNBOOK.md to a running app on the fake gateway, then one tiny real campaign to your own addresses via the SES simulator and a test inbox.

## v1.1 (after the first real send)

Slice 5: SNS events (F-12), auto-pause (F-13), daily backups (F-14), diagnostics (F-11), admin TOTP. Slice 6: security addendum S1, final adversarial audit, mutation testing.

## Desktop pivot slices D1 to D9 (ADR-13, deliver before 24 Dec 2026)

Supersedes the v1.1 ordering above as the next work; F-12 to F-14 remain post-launch
unless a slice pulls one forward. Muse opens PRs, Hamsini reviews and merges.
App-side slices (D2, D6, D7) and the service-side slice (D4) proceed in parallel;
packaging (D3) starts as soon as D2 lands so installer problems surface early. The
Windows build workflow is blocked on the Muse GitHub App's missing Workflows
permission (owner grant or web-editor paste) and is a release blocker for D3/D9.

- D1 (this slice): ADR-13 plus PRD, ARCHITECTURE and BUILD_PROMPTS rewrite for the pivot. Docs only.
- D2: per-user configuration (sender identity, postal address, company name, daily cap, SES credentials) replacing single-client assumptions. Depends on D1.
- D3: desktop packaging — PyInstaller on a GitHub Actions `windows-latest` runner, desktop launcher (random port, app-data paths, embedded window), DPAPI credential storage, installer, checksum. Depends on D2.
- D4: account and verification service (Cloudflare Workers + D1 default): signup, email OTP, domain-ownership proof, automated risk scoring, grey-zone document review (government ID, business registration, authorisation proof, sample email), licence tokens, audit log. Nobody pre-approved, including the original client. Depends on D1.
- D5: desktop app to account service: wizard login, licence gate with maximum 48-hour offline grace, suspension effective within 24 to 48 hours. Depends on D3 and D4.
- D6: bring-your-own SES setup wizard with live identity, DKIM, sandbox/production and quota checks plus simulator test send. Depends on D2.
- D7: anti-impersonation screening of From display name and template content against the government, bank and major-brand blocklist, with verified-domain matching. Depends on D2.
- D8: download site on our domain (Pages + R2): product page, installer, SHA-256 checksums, SmartScreen guidance, setup docs. Repository private before the page goes live. Depends on D3.
- D9: end-to-end verification on a clean Windows machine: download, install, signup, verification, SES sandbox setup, simulator campaign; verification driver updated for the new flows. Depends on D5 to D8.

Out of scope by 24 Dec 2026: payments, silent auto-update, non-Windows platforms,
paid identity-verification providers, automated document KYC. Code signing is the
first post-launch upgrade; v1 installer is unsigned with checksums.

Verification artifacts (Lauren Tan principles; see AGENTS.md and ADR-13): D1 docs +
`make check`; D2 config tests; D3 windows runner build + smoke test + checksum;
D4 approval-routing tests incl. no-token-before-approval; D5 licence expiry and
suspension tests; D6 fake-SES wizard tests + simulator contract; D7 screening
tests; D8 checksum verification; D9 clean-install driver evidence. Every correction
becomes a deterministic check or is eliminated by architecture; prose is last.
