# Claims Mailer

Sends up to 500 individual, personalized emails per day for one client through Amazon SES, paced across the working day in randomized batches so the mail resembles normal human sending. Compliance is built in: every message carries a system-owned footer and one-click unsubscribe headers that the client cannot edit or remove, and an unsubscribed address is never emailed again.

> **Note:** this is a private, single-client application, delivered once and designed to run without developer intervention. Real SES sending is pending the client's AWS setup (identity, DNS, production access); until then the app runs fully against a fake mail gateway that records mail locally and sends nothing.

## Overview

| | |
|---|---|
| **What it does** | Three-step flow: edit a template, upload a CSV/XLSX recipient list (max 500), review and schedule |
| **Sending cap** | 500 emails/day across all campaigns, paced 08:00–18:00 Mon–Fri, with a new-domain warm-up ramp (50 → 500) |
| **Compliance** | Unsubscribe link + one-click headers + postal address on every message; suppression checked at upload and again at send time |
| **Stack** | Python 3.12, FastAPI + Jinja2 (no external web assets), SQLite, boto3/SES, openpyxl, argon2, pyotp |
| **Shape** | One process (web server + background sending worker), one SQLite file, one health endpoint |
| **Output** | Individual emails via SES from a dedicated sending subdomain; dashboard with pause/resume and needs-review handling |

## Quick start

Requires Python **3.12** exactly (the package pins `==3.12.*`). Check with `python3.12 --version`.

### Option A: one command (recommended)

After the one-time setup in Option B steps 1–3:

```bash
PYTHON=.venv/bin/python make run
```

This starts the app at http://127.0.0.1:8000 on the fake gateway — it records mail in memory and sends nothing real. Press `Ctrl+C` to stop. Verify with `curl http://127.0.0.1:8000/healthz`.

### Option B: step by step

| Step | Command | What it does |
|---|---|---|
| 1 | `python3.12 -m venv .venv` | Creates the virtual environment |
| 2 | `.venv/bin/python -m pip install -e ".[dev]"` | Installs the app and dev tools |
| 3 | `cp .env.example .env` | Creates the config file — then edit every placeholder (see below) |
| 4 | `PYTHON=.venv/bin/python make check` | Runs format, lint, strict types, import contracts, guardrails and the full test suite |
| 5 | `PYTHON=.venv/bin/python make run` | Starts the app locally on the fake gateway |
| 6 | `PYTHON=.venv/bin/python make test-e2e` | Runs the Playwright verification driver (screenshots in `artifacts/`) |
| 7 | `.venv/bin/python -m pip_audit` | Scans installed dependencies for known vulnerabilities |
| 8 | `PYTHON=.venv/bin/python make test-manual` | SES simulator contract test — needs real AWS credentials, never runs in CI |

**To run the app locally, do steps 1–3, then 5. Steps 4 and 6–8 are verification.**

Configuration notes:

- `.env` must have real values for every required setting (timezone, postal address, company name, sender/reply-to addresses, public base URL, unsubscribe secret, client email, SNS topic ARN, AWS region, database path). The app refuses to start on a missing or invalid value and names the variable. `RUNBOOK.md` section 3 explains each one.
- For local HTTP, set `COOKIE_SECURE=false` in `.env` or sign-in cookies will not stick.
- On the fake gateway, sign-in codes are recorded inside the process and cannot be read from outside, so a human cannot complete sign-in against a bare `make run`. The sign-in flow is proven by the HTTP integration tests and the verification driver; real codes arrive by email once SES is configured.
- The driver needs a one-time `.venv/bin/python -m playwright install --with-deps chromium`.
- Never commit `.env`; it is git-ignored.

## Repository structure

```
claims-mailer/
├── Makefile                  # check, test-e2e, test-manual, run
├── pyproject.toml            # pinned deps, ruff/mypy/pytest config
├── .env.example              # every config variable, with comments
├── RUNBOOK.md                # install, SES setup, deploy, operations
├── HANDOVER.md               # what was built, proven, and not proven
├── docs/
│   ├── PRD.md                # product requirements, feature IDs F-01…F-15
│   ├── ARCHITECTURE.md       # design, ports, sending/persistence rules
│   ├── UI_UX.md              # screens, copy, accessibility
│   ├── BUILD_PROMPTS.md      # build slices and completion state
│   └── ADR/                  # recorded decisions (ADR-1…ADR-12)
├── src/mailer/
│   ├── domain/               # pure decisions: scheduler, rendering, tokens, ports
│   ├── application/          # use cases: importing, sending engine, auth, admin
│   ├── infra/                # SQLite repositories, SES + fake gateways, worker
│   ├── web/                  # routes, templates, security middleware
│   ├── bootstrap.py          # wires everything together
│   └── config.py             # typed settings; refuses invalid config
├── tools/
│   ├── driver/               # Playwright verification driver (screenshots, axe)
│   └── checks/               # custom guardrail checks run by make check
└── tests/                    # unit, property, integration, guardrail canaries
```

Dependencies point inward only (`domain` → `application` → `web`/`infra`), enforced by import-linter. Only `application/sending.py` may call the mail gateway, and only `infra/mail/ses_gateway.py` may call SES.

## Verification

Measured 9 December 2026 on the merged `main`:

| Check | Result |
|---|---|
| `make check` (format, ruff, mypy strict, import contracts, custom guardrails, tests) | **618 passed**, 4 deselected, zero warnings |
| Playwright driver (`make test-e2e`) | **11/11 features pass**, screenshots reviewed against `docs/UI_UX.md`, axe **0 serious/critical** issues across 10 screens |
| `pip-audit` | **No known vulnerabilities** (27 found initially, all cleared by pin bumps — ADR-12) |
| Clean-clone run | Fresh clone → install → `make check` green → app up on fake gateway → `/healthz` ok → security headers and 413 limits verified live |

The sending invariants are proven by a stateful property test that simulates schedule, tick, crash, restart, unsubscribe and pause, and asserts no double-send and suppressed-never-emailed throughout.

## Compliance invariants

These hold by construction and are covered by tests that fail if they break:

- No email is sent twice.
- A suppressed address is never emailed (checked at upload and again at send time).
- Never more than the daily cap (500, with warm-up ramp).
- Every marketing message contains the unsubscribe link, the one-click unsubscribe headers and the postal address.
- After a crash, uncertain sends become "needs review" for a human decision — never an automatic resend.
- After downtime, remaining sends are re-planned — never sent in a burst.

## Key limitations and status

- **The real SES send has not been done yet.** It is a client-owned manual step: complete the SES identity, DNS, production-access and credential steps in `RUNBOOK.md` section 5, then the simulator contract test and tiny-campaign checklist in section 6. Everything so far is verified against the fake gateway and the test suite.
- **CI runs the `check` job on every push.** The `e2e` and `pip-audit` jobs are defined and verified locally but are not yet in the pushed workflow; they land with a one-file workflow update.
- **Bounces and complaints are manual in v1.** Automatic SNS handling (F-12) and the auto-pause guard (F-13) are v1.1. Until then, the SES console check after every campaign in `RUNBOOK.md` section 8.2 is a required procedure, and early campaigns stay small.
- **SPF/DMARC are verified by DNS procedure, not in-app.** The Status page checks DKIM through SES.
- **No inbox-placement guarantee.** Pacing, authentication and suppression maximize the chance of inbox delivery; promotional mail may still land in Gmail's Promotions tab.
- **Single process by design.** One server, one database file, a file lock against double-starts. Sized for 500 emails a day; not multi-tenant or clustered.

v1.1 scope (after the first real campaign): SNS bounce/complaint handling, auto-pause guard, daily backups, diagnostics export, admin TOTP, mutation testing and a final security audit.

## Troubleshooting

| Problem | Fix |
|---|---|
| App exits at startup naming a variable | Fix the named `.env` value (`RUNBOOK.md` section 3); the error lists every problem found |
| Sign-in cookies do not stick locally | Set `COOKIE_SECURE=false` in `.env` for local HTTP |
| Dashboard: paused because the mail provider reported a setup problem | Open the Status page, fix the failing item (identity, sandbox, credentials), then Resume |
| Status: sending approved not OK | SES production access not granted yet — complete `RUNBOOK.md` section 5.4; scheduling stays disabled until approved |
| Sign-in code never arrives | Check `CLIENT_EMAIL`, spam folder, and sandbox identity verification; codes expire after 10 minutes |
| Upload rejected: too many valid rows | More than 500 valid recipients — split the list; the app rejects rather than truncates |
| Upload report shows many skipped rows | Download the skipped-rows CSV from the report and fix the source list |
| Second process refuses to start | The file lock is held by the running process — stop it first; never run two copies on one database |

The full table, with SES console checks, needs-review handling and backup/restore, is in `RUNBOOK.md` sections 8–11. The in-app **Status** page is the first diagnostic for most problems.

## Documentation

- [`docs/PRD.md`](docs/PRD.md) — product requirements and feature IDs
- [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) — how the system is built
- [`RUNBOOK.md`](RUNBOOK.md) — install, configure, SES setup, deploy, daily operations
- [`HANDOVER.md`](HANDOVER.md) — what was built, what is proven, and what is not
- [`AGENTS.md`](AGENTS.md) — rules for coding agents working in this repo
- [`packaging/README.md`](packaging/README.md) — Windows desktop build, installer, checksums

Run the desktop app from source with `python -m mailer.desktop`; it binds 127.0.0.1 on a random port, keeps its data in the per-user app-data folder, and opens the UI in the default browser.
