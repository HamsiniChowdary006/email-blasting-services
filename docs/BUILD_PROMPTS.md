# Build Prompts

How to use these with free-tier coding agents (Claude Code, Codex, Copilot, Antigravity):

- Repository layout before you start: `AGENTS.md` at the root; `PRD.md`, `ARCHITECTURE.md`, `UI_UX.md` inside `docs/`. Commit them first.
- Run the prompts in order, one per session, on a fresh branch. Merge only when `make check` passes and the reviewer step (below) is done.
- Tools differ in which instruction file they auto-load, so every prompt starts with "read AGENTS.md". Do not skip that line.
- Free tiers run out. Each prompt is small enough to finish in one session. If a session stops early, start a new one with the "Resume prompt".
- Use a different agent to review than the one that wrote the code (see "Review prompt"). The point is verification, not more generation.
- Do the guardrails prompt (P0) before any feature. Checks first, code second.

## Shared preamble (paste at the top of every prompt)

```
You are working in the email blasting services repository. First read AGENTS.md, then the docs named in this task.
Docs are authoritative. If anything is ambiguous or contradictory, stop and tell me instead of guessing.
Do not write comments. Do not add dependencies. Do not weaken any check.
Finish only when `make check` passes with zero warnings. Report: what changed, which feature IDs you exercised, evidence location, anything unverified.
```

## Resume prompt

```
[preamble] A previous session stopped partway through task <PN>. Run `git status` and `git diff`, compare against the task description below, list what is done and what is missing, then finish only what is missing. Do not redo finished work or refactor unrelated code.
<paste the task text again>
```

## Review prompt (use a different agent than the author)

```
[preamble] You are a reviewer, not an author. Do not modify files except to add failing tests that prove a defect.
Review the diff of branch <branch> against main using docs/PRD.md, docs/ARCHITECTURE.md, docs/UI_UX.md and AGENTS.md.
1. Check every rule in AGENTS.md against the diff.
2. Try to break the three invariants (no duplicate send, no suppressed send, never over daily cap). Write the failing test if you can.
3. Look for patterns a future agent would copy that are wrong, duplicated, or inconsistent with existing patterns.
4. Check that no check, lint rule, type setting or test was weakened.
Output: a list of defects ordered by severity, each with file, line, why it matters, and the structural fix (type, check, or test) rather than advice.
```

## Mistake-to-guardrail prompt (use whenever a review finds the same class of mistake twice)

```
[preamble] Defect class: <describe>. Do not fix the instances yet.
1. Propose the cheapest structural change that makes this class unwritable (type, port, state, directory rule).
2. If impossible, implement a check in tools/checks/ whose message states what to do instead, plus a canary in tests/guardrails/.
3. Then fix all existing instances and add a regression test.
```

---

## P0: Guardrails and skeleton (no features)

```
[preamble] Read docs/ARCHITECTURE.md sections 3, 4, 14 and 15 and AGENTS.md.
Create the repository skeleton and every automated guardrail, with no product code yet.
Deliver:
- pyproject.toml with pinned versions, Python 3.12, only the allowed dependencies; ALLOWED_DEPS.txt.
- Package layout exactly as in ARCHITECTURE.md section 4, with empty __init__ files.
- ruff config (strict, with banned APIs, complexity, argument limits, no Any, no TODO), mypy strict config, import-linter contracts for every dependency rule in section 4, including the third-party import restrictions (boto3, sqlite3, openpyxl and csv).
- tools/checks/ with each custom check from section 15. Each failure message must name the file, line, and what to do instead.
- tests/guardrails/: for every custom check and every import-linter contract, a deliberately violating sample and a test asserting the check fails on it.
- Makefile targets: check, test-e2e, mutate, run (stubs allowed for e2e, mutate and run).
- CI workflow that runs `make check`.
- docs/ADR/ with ADR-1 to ADR-6 as one short file each (decision and reason, 5 lines max).
Done when: `make check` passes on the empty skeleton and every canary test fails the check it targets when the check is disabled.
```

## P1: Domain values and state machine

```
[preamble] Read ARCHITECTURE.md sections 5 and 7, PRD.md section 5.
Implement in domain/: EmailAddress (normalized, validated value object), typed ids, error classes (transient, permanent, configuration), the ports in section 5 (protocols only), and the recipient state machine as a data table with a single transition function that raises on illegal transitions.
Tests: unit tests for every legal and illegal transition; a test that parses the transition table from docs/ARCHITECTURE.md section 7 and compares it with the code table; hypothesis tests for email normalization (idempotent, never accepts header-injection characters, unicode edge cases).
Done when: domain coverage on these modules is 100 percent branch and `make check` passes.
```

## P2: Scheduler

```
[preamble] Read ARCHITECTURE.md sections 6 and 11. Implement domain/scheduler.py as a pure function using the Rng port and typed config, exactly per section 6 (day allocation with ramp, shuffle, batch sizes, proportional slots, minimum gaps, hourly cap with bounded resampling and deterministic fallback, DST-safe local windows).
Tests:
- Unit tests for the worked cases: n smaller than min batch, n equal to daily capacity, starting mid-day, starting after the window, weekend rollover, DST change days, ramp days.
- hypothesis property tests for every invariant listed at the end of section 6, over random n, start times, configs and seeds.
- A test showing the fallback path is reachable and valid.
Then run `make mutate` for this module and add tests until no mutants survive (report any that you believe are equivalent mutants).
Done when: properties pass with at least 500 examples each, mutation score is reported, and `make check` passes.
```

## P3: Persistence

```
[preamble] Read ARCHITECTURE.md sections 10 and 11. Implement infra/db/: connection setup (WAL, foreign keys on, busy timeout), numbered SQL migrations applied at startup in transactions with an automatic pre-migration backup, and one repository class per port using only parameterized literal SQL. Add the single-process file lock.
Tests: integration tests on a temp database for every repository method; a migration test applying all migrations from empty; a test that two connections cannot both claim the same recipient (the claim must be an atomic conditional update); a test that a second process cannot start.
Done when: repository tests cover every public method and `make check` passes.
```

## P4: List import

```
[preamble] Read PRD.md F-03 and UI_UX.md section 4.2. Implement application/importing.py and infra/files/ readers for CSV and XLSX behind a port. Requirements: encoding handling (utf-8 with BOM, then cp1252), delimiter detection limited to comma, semicolon and tab, header normalization, required email column, optional columns, list_type validation, formula-prefix neutralization, size and row caps, duplicate removal, suppression filtering, the 500 limit that rejects rather than truncates, and a structured report with per-row skip reasons and a downloadable skipped-rows file.
Tests: example-based tests for each skip reason; hypothesis fuzzing of CSV bytes and generated XLSX files (never crashes, never accepts an invalid address, never exceeds caps, output is deterministic); an XLSX with formulas and a zip-bomb-like file are handled safely.
Done when: fuzz tests pass and `make check` passes.
```

## P5: Template and rendering

```
[preamble] Read PRD.md F-02 and ARCHITECTURE.md section 9. Implement domain/rendering.py: placeholder parsing with a closed allowed set, rejection of unknown placeholders with a "did you mean" suggestion, plain-text rendering, a simple HTML alternative generated from the text (escaped), the mandatory footer (postal address and unsubscribe link) added by the system, and the header set (List-Unsubscribe, List-Unsubscribe-Post, Reply-To). Rendering must fail if the footer or unsubscribe URL is absent; make the success path impossible to reach without them by type design (for example a RenderedMessage that can only be built by the render function).
Tests: property tests (output always contains the footer and link, placeholders never leak, user content is always escaped in HTML, no header injection through names or subjects), snapshot tests of the default template.
Done when: `make check` passes.
```

## P6: Unsubscribe and suppression

```
[preamble] Read PRD.md F-06, F-07 and ARCHITECTURE.md section 9, UI_UX.md 4.5 and 4.6. Implement domain/tokens.py (HMAC-SHA256 unsubscribe tokens, constant-time verification, no expiry), application/unsubscribing.py, the suppression service, and the public routes: GET shows a confirmation page without changing state, POST unsubscribes idempotently and serves the one-click header. Include the client-facing suppression list view and export (no delete).
Tests: tampered, truncated and replayed tokens; idempotence; a stateful hypothesis test that a suppressed address is excluded from any later scheduling or sending; GET never mutates (assert the database is unchanged).
Done when: feature IDs F-06 and F-07 are driven through the app, screenshots saved, `make check` passes.
```

## P7: Mail gateway and sending worker

```
[preamble] Read ARCHITECTURE.md sections 5, 8, 9 and AGENTS.md invariants. Implement: the fake gateway (controllable outcomes), the SES v2 adapter in infra/mail/ses_gateway.py (error classification into transient, permanent and configuration; custom headers included), application/sending.py with the claim-then-send worker exactly as in section 8 (atomic claim, suppression and cap re-check at claim time, retry with backoff, needs_review at startup, lateness re-planning, pause and license checks), and the worker thread with heartbeat.
Tests:
- Unit and integration tests for each outcome class and each pause condition.
- A hypothesis stateful machine that performs random sequences of schedule, tick, advance clock, crash, restart, duplicate provider event, unsubscribe and pause, asserting after every step: no recipient sent twice, no suppressed recipient sent, daily cap never exceeded, no burst after downtime.
- A manual-marked contract test file for SES simulator addresses (success, bounce, complaint, suppression list); document how a human runs it.
Run `make mutate` on application/sending.py and close gaps.
Done when: the stateful test runs at least 200 sequences and `make check` passes.
```

## P8: Provider events and auto-pause guard

```
[preamble] Read PRD.md F-12, F-13 and ARCHITECTURE.md section 9. Implement POST /events/ses: SNS signature verification (certificate host pattern check, topic ARN match, timestamp sanity), subscription confirmation, deduplication by message id, hard-bounce and complaint handling into suppression and state transitions, and the guard that sets the auto-pause flag by rate thresholds after the minimum sample.
Tests: valid and invalid signatures (use generated test certificates), replayed and malformed messages, unknown topic, ordering (event arriving before the sent status), thresholds at exact boundaries.
Done when: F-12 and F-13 are driven through the app with fake events, evidence saved, `make check` passes.
```

## P9: Authentication

```
[preamble] Read PRD.md F-01 and UI_UX.md 4.1 and ARCHITECTURE.md section 16. Implement OTP login (hashed codes, expiry, attempt limit, lockout, resend throttle), allow-list check with a non-revealing response, sessions with idle and absolute expiry, rate limiting by account and IP, CSRF protection, secure cookie settings, and OTP delivery through application/sending.py as a transactional message outside the daily cap.
Tests: every limit at its boundary using the fake clock; code reuse; concurrent attempts; session fixation; CSRF on every state-changing route (write a test that enumerates all routes and fails if a state-changing one lacks CSRF or auth, excluding the two documented exceptions).
Done when: F-01 driven end to end, `make check` passes.
```

## P10: Web UI

```
[preamble] Read UI_UX.md completely, PRD.md F-02 to F-09 and F-15. Implement the web layer: Jinja templates, HTMX partial updates, system font stack and color tokens with a dark variant, the three-step flow, dashboard with pause, resume, cancel and needs-review resolution, status and diagnostics pages, banners, every state in UI_UX.md section 6. No external assets.
Rules: routes call application use cases only; no business logic in routes or templates; all user-facing messages come from one messages module.
Tests: route tests for each screen and state; an accessibility scan with axe-core through Playwright that must report zero serious violations; screenshots of every screen and state at 360px and 1280px in light and dark.
Done when: you have read the screenshots and compared them to UI_UX.md, listed deviations, and `make check` passes.
```

## P11: Admin and license

```
[preamble] Read PRD.md F-10, F-11 and ARCHITECTURE.md sections 5 and 16. Implement the LicenseProvider port with a database-backed adapter, the hidden /admin area (Argon2 password, TOTP, separate session), the suspend and restore switch with audit log, enforcement points (login blocked, worker stops within one tick, in-flight claims finish safely), diagnostics export with redaction tests.
Tests: suspension during an active campaign (no further sends, nothing lost, resume re-plans without a burst); admin routes unreachable without admin auth; diagnostics file contains no recipient addresses or secrets (test with canary strings).
Done when: F-10 and F-11 driven end to end, `make check` passes.
```

## P12: Verification driver and end-to-end scenarios

```
[preamble] Read PRD.md Appendix A, ARCHITECTURE.md section 14. Build tools/driver: a Playwright-based CLI that starts the app with the fake gateway and fake clock, can advance the clock, inject provider events and crash and restart the process, and exercises a feature by its ID, saving screenshots and a JSON evidence file under artifacts/. Convert Appendix A into a machine-readable feature list that the driver iterates.
End-to-end scenarios to implement: full happy path over a simulated day; list larger than today's capacity rolling to tomorrow; unsubscribe then re-upload the same address; crash in the middle of a send and needs-review resolution; downtime of several hours with re-planning; high bounce rate triggering auto-pause; license suspension mid-campaign.
Done when: `make test-e2e` runs every feature ID in the map, each producing evidence, and `make check` passes.
```

## P13: Hardening, backups, handover

```
[preamble] Read PRD.md sections 6, 9 and ARCHITECTURE.md sections 11 to 16. Implement the daily backup task (SQLite online backup API, retention 14, integrity check after each backup, failure shown on the Status page), dependency hash pinning and pip-audit in CI, security headers, request size limits, startup self-check. Write RUNBOOK.md for a developer who has never seen the project: required settings, AWS SES setup including subdomain, DNS records (SPF, DKIM, DMARC), requesting production access (include suggested wording), deployment steps independent of hosting provider, backup restore, how to suspend access, a troubleshooting table by Status page message. Write HANDOVER.md for the client in plain language: what the app does, what it cannot guarantee (inbox placement), what is not covered by "no fixes" (provider changes, expired credentials), how the warm-up works.
Then run the full suite: check, e2e, mutation on critical modules, a 2000-iteration run of the stateful test, and report results.
Done when: a clean clone can follow RUNBOOK.md to a running app against the fake gateway, and all gates pass.
```

## Final audit (two different agents, run both)

```
[preamble] Act as an adversarial auditor for release. You may only add failing tests and a written report.
Goals: (1) find any path that sends without the footer or headers, sends to a suppressed address, sends twice, or exceeds the daily cap; (2) find any way to bypass login, CSRF or the license switch; (3) find any crash on hostile uploads or webhook bodies; (4) find any place where UI text contradicts docs/UI_UX.md; (5) list every deviation from AGENTS.md.
For each finding give a reproducing test and the structural fix.
```
