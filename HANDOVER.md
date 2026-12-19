# Claims Mailer Handover

Delivery note for the client and the developer who maintains this after handover. Operations live in `RUNBOOK.md`; this file says what was built, what is proven, and what is not.

## What the app does

Claims Mailer lets one client send up to 300 individual, personalized emails per day from a dedicated sending subdomain through Amazon SES. Sends are paced across the working day in randomized batches so mail resembles normal human sending. Compliance is built in: every message carries a system-owned footer (company name, postal address, unsubscribe link) and one-click unsubscribe headers that the client cannot edit or remove, and unsubscribed addresses are never emailed again.

Core guarantees, enforced in code and proven by property tests:

- No email is sent twice.
- A suppressed address is never emailed (checked at upload and again at send time).
- Never more than the daily cap (300, with a new-domain warm-up ramp).
- After a crash, uncertain sends become "needs review" for a human decision — never an automatic resend.
- After downtime, remaining sends are re-planned — never sent in a burst.

## Feature status (PRD IDs)

| ID | Feature | Status |
|----|---------|--------|
| F-01 | Login with one-time code | Done (v1) |
| F-02 | Template editing with locked footer | Done (v1) |
| F-03 | CSV/XLSX upload with skip report and 500 cap | Done (v1) |
| F-04 | Review and schedule | Done (v1) |
| F-05 | Paced delivery | Done (v1) |
| F-06 | Unsubscribe (link + one-click headers) | Done (v1) |
| F-07 | Suppression list view and export | Done (v1) |
| F-08 | Pause and resume | Done (v1) |
| F-09 | Needs-review resolution | Done (v1) |
| F-10 | Developer admin with suspend/restore | Done (v1, password only; TOTP is v1.1) |
| F-11 | Diagnostics export | v1.1, not built |
| F-12 | Automatic bounce/complaint handling (SNS webhook) | v1.1, not built — v1 uses the manual SES-console procedure in RUNBOOK section 8.2 |
| F-13 | Auto-pause guard | Done (ADR-21) — acts on recorded outcomes; event ingestion is F-12 v1.1 |
| F-14 | Automatic daily backups | v1.1, not built — v1 has automatic pre-migration backups plus the manual procedure in RUNBOOK section 10 |
| F-15 | Daily cap and warm-up ramp | Done (v1) |
| — | Retries with backoff for temporary failures | Done (v1) |

## Architecture in one page

One process, one SQLite file, synchronous Python 3.12 (FastAPI + Jinja2, no external web assets). The code is layered so mistakes are hard to write:

- `domain/` — pure decisions: scheduler, recipient state machine, message rendering, unsubscribe tokens, ports. No I/O, no system clock, no randomness except through ports.
- `application/` — use cases: importing, campaigns, the sending engine (the only module allowed to call the mail gateway), auth, admin, status.
- `infra/` — adapters: SQLite repositories, SES and fake mail gateways, CSV/XLSX readers, worker, clock/RNG/secrets.
- `web/` — routes, templates, security-headers and request-size-limit middleware.
- `bootstrap.py` wires everything; `config.py` parses typed settings from the environment and refuses to start on invalid values.

Sending is crash-safe by construction: a recipient is claimed in a database transaction before any network call, the outcome is recorded after, and anything left mid-send at startup becomes needs-review. Ship hardening (P13) adds security headers on every response (CSP, HSTS behind HTTPS, framing/referrer/permissions policies), request body limits (5 MiB uploads, 64 KiB forms, rejected with a 413 page before parsing), and a pip-audit CI job that fails on known dependency vulnerabilities.

## How to verify

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -e ".[dev]"
PYTHON=.venv/bin/python make check      # everything: lint, types, contracts, tests
PYTHON=.venv/bin/python make test-e2e   # Playwright driver + screenshots in artifacts/
PYTHON=.venv/bin/python make test-manual # SES simulator contract test (real credentials)
.venv/bin/python -m pip_audit           # dependency vulnerability scan
```

`make check` is the gate: it must pass with zero warnings. The driver needs a one-time `.venv/bin/python -m playwright install --with-deps chromium`; CI runs it on every push and uploads the screenshots as an artifact.

## Where things live

| Document | Contents |
|----------|----------|
| `RUNBOOK.md` | Install, configure, SES setup, deploy, daily operations, backup, troubleshooting |
| `docs/PRD.md` | Product requirements and feature IDs (Appendix A is the driver map) |
| `docs/ARCHITECTURE.md` | How the system is built; sections 13–16 cover observability, verification and security |
| `docs/UI_UX.md` | Screens, copy rules, accessibility requirements |
| `docs/BUILD_PROMPTS.md` | Build slices and completion state |
| `docs/ADR/` | Recorded decisions (ADR-12 covers the P13 dependency security bumps) |
| `AGENTS.md` | Rules for coding agents working in this repo |
| `.env.example` | Every configuration variable with comments |

## Known limitations and unverified items

Read this section before the first real campaign.

1. **The real SES send has not been done yet.** All verification so far uses the fake gateway and the test suite. The first real send is a client-owned manual step: complete RUNBOOK section 5 (SES identity, DNS, production access, credentials — all in the client's AWS account), then the simulator contract test and tiny-campaign checklist in RUNBOOK section 6.
2. **Driver screenshots are produced by CI, not yet reviewed locally.** The Playwright driver (P12) is wired into CI (`make test-e2e`); its screenshots and accessibility report land in the CI artifact. Review them there before handover sign-off.
3. **SPF/DMARC are verified by DNS procedure, not in-app.** The Status page checks DKIM through SES. SPF and DMARC correctness follows the RUNBOOK section 5.2 records and DMARC reports.
4. **Bounce/complaint event ingestion is manual in v1.** Automatic SNS handling (F-12) is v1.1; the auto-pause guard (F-13, ADR-21) pauses sending when recorded outcomes cross 5% bounce / 0.1% complaint after 50 outcomes. Until F-12 ships, RUNBOOK section 8.2 (SES console check after every campaign) remains a required operating procedure, and early campaigns must stay small.
5. **No inbox-placement guarantee.** Pacing, authentication and suppression maximize the chance of inbox delivery; no tool can promise primary-inbox placement, and promotional mail may land in Gmail's Promotions tab.
6. **Licensing is a database flag.** Suspend/restore (F-10) is enforced by the app itself via `/admin`; the hosting/licensing mechanism decision (PRD D4) was deliberately left behind that interface.
7. **Single process by design.** One server, one database file, a file lock against double-starts. This is sized for 300 emails a day; it is not a multi-tenant or clustered system.

## Support procedures

Day-to-day operation, SES console checks, needs-review handling, suspend/restore, backup/restore and troubleshooting are all in `RUNBOOK.md` (sections 8–11). The in-app **Status** page is the first diagnostic for most problems: each failing item explains the fix in plain language.

## Build completion state

Slices 1–4 are complete: P0–P13 are done (guardrails, domain, scheduler, persistence, importing, rendering, unsubscribe, gateways, sending engine with the stateful invariant test, auth, UI/dashboard/admin, Playwright driver, ship hardening with this runbook and handover). `docs/BUILD_PROMPTS.md` records the done list. Remaining work is the v1.1 scope (Slice 5: SNS events, auto-pause, daily backups, diagnostics, admin TOTP; Slice 6: security addendum, mutation testing, final audit), to be built after the first real campaign has gone out cleanly.
