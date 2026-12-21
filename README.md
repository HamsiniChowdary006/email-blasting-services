# Claims Mailer

Claims Mailer is a desktop application that lets a verified business send
individual, personalized emails to its own contacts through **its own Amazon
SES account**, paced across the day under a 300-emails-per-day cap (the hard maximum), with compliance built
in. It is a standard product: anyone can download it from our domain, create
an account, and — once verification approves them — connect their own SES
and send. Nobody is pre-approved, and sending stays locked until verification
and licensing say otherwise.

The system has two parts:

- **Desktop app** (`src/mailer/`) — runs on the user's Windows PC as a
  packaged `.exe` (or from source, below). Contact lists, templates, campaign
  data and SES keys stay on the user's machine; keys are stored
  DPAPI-encrypted on Windows. The UI is served locally on `127.0.0.1` and
  opened in the default browser.
- **Account service** (`src/service/`) — the small hosted part we run. It
  owns accounts, email-code (OTP) sign-in, automated verification with a
  manual document-review path for grey-zone applicants, licences (max 48h
  offline, so suspension stops sending within 24–48h), and the owner admin
  panel. It never sees contact lists or email content.

Compliance invariants, enforced by tests: no email is sent twice; a
suppressed (unsubscribed/bounced/complained) address is never emailed again;
never more than 300 emails in a day; sending auto-pauses if recorded
bounce rates exceed 5% or complaint rates exceed 0.1% (after at least 50
outcomes in a rolling 7-day window) until the user explicitly resumes;
every marketing message carries an
unsubscribe link, one-click unsubscribe headers and the postal address;
after a crash uncertain sends become "needs review", never an automatic
resend; after downtime sends are re-planned, never burst. Users cannot
impersonate a government body, bank or another company — the sender must
belong to the verified domain on the account and names/content are screened.

Stack: Python 3.12, FastAPI + Jinja2 (no external web assets, works
offline), SQLite, boto3/SES, openpyxl, argon2, pyotp.

## Prerequisites

- **Python 3.12 exactly** (the package pins `==3.12.*`). Check with
  `py -3.12 --version` on Windows or `python3.12 --version` elsewhere.
- **Git**, to clone the repository.
- Windows 10/11 to build or run the packaged desktop app. Running from
  source also works on Linux/macOS for development.
- Optional, only for real email: a [Resend](https://resend.com) account
  (OTP codes from the account service) and/or an AWS account with SES
  (campaign sending, and optionally OTP codes). **Local development needs
  neither** — dev mode shows OTP codes in the terminal and the fake gateway
  records campaign mail locally without sending anything.

## Setup (fresh clone)

Windows (PowerShell):

```powershell
git clone https://github.com/HamsiniChowdary006/email-blasting-services.git
cd email-blasting-services
py -3.12 -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
```

If PowerShell blocks activation, run
`Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once, then activate
again.

Linux/macOS (bash):

```bash
git clone https://github.com/HamsiniChowdary006/email-blasting-services.git
cd email-blasting-services
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[dev]"
```

> **Secrets rule:** API keys and tokens are supplied **only** through
> environment variables in the terminal that starts a process (or the
> hosting platform's secret settings in production). Never paste a key into
> any file in this repository, and never commit one. The service refuses to
> start when a required variable is missing or too short, and the error
> names the variable.

## Run it locally (two terminals)

### Terminal 1 — account service

PowerShell:

```powershell
$env:SERVICE_APP_SECRET = "test-secret-for-localhost-only-32chars"
$env:SERVICE_ADMIN_TOKEN = "test-admin-token-for-localhost-only"
$env:SERVICE_OTP_PROVIDER = "dev"
$env:SERVICE_COOKIE_SECURE = "false"
$env:SERVICE_DATABASE_PATH = "$PWD\data\service.db"
$env:PYTHONPATH = "src"
python -m service
```

bash:

```bash
export SERVICE_APP_SECRET="test-secret-for-localhost-only-32chars"
export SERVICE_ADMIN_TOKEN="test-admin-token-for-localhost-only"
export SERVICE_OTP_PROVIDER="dev"
export SERVICE_COOKIE_SECURE="false"
export SERVICE_DATABASE_PATH="$PWD/data/service.db"
export PYTHONPATH="src"
python -m service
```

The service listens on `http://127.0.0.1:8100`. Leave this terminal visible:
in `dev` mode no email is sent and every signup/login code is printed here as
`DEV OTP for a***@example.com: 123456`. Type that code into the app.

### Terminal 2 — desktop app

Same folder, virtual environment active. PowerShell:

```powershell
$env:PYTHONPATH = "src"
$env:CLAIMS_MAILER_GATEWAY = "fake"
$env:CLAIMS_MAILER_ACCOUNT_SERVICE_URL = "http://127.0.0.1:8100"
$env:CLAIMS_MAILER_APP_DATA = "$env:TEMP\claims-mailer-test"
python -m mailer.desktop
```

bash:

```bash
export PYTHONPATH="src"
export CLAIMS_MAILER_GATEWAY="fake"
export CLAIMS_MAILER_ACCOUNT_SERVICE_URL="http://127.0.0.1:8100"
export CLAIMS_MAILER_APP_DATA="/tmp/claims-mailer-test"
python -m mailer.desktop
```

Your browser opens the app at `http://127.0.0.1:<random port>` (the URL is
also written to `runtime.json` inside the app-data folder; `<url>/healthz`
should report `"status": "ok"`). `fake` gateway means campaign mail is
recorded locally and nothing is sent — no AWS needed. Using a throwaway
app-data folder lets every test run start clean: stop with `Ctrl+C` and
delete the folder to reset. Without the env overrides the app defaults to
the placeholder account service `https://accounts.example.com` and the real
SES gateway, so sending stays off — by design.

### Owner admin panel

With the service running as above, open `http://127.0.0.1:8100/admin` and
sign in with the `SERVICE_ADMIN_TOKEN` value. You get a dashboard, all
accounts (verification/risk/licence state, suspend/reactivate), the
grey-zone review queue (approve/reject with a required note; approval needs
verified email, domain proof and all four documents — each document
can be opened from the queue, and viewing is audit-logged), and the audit log. A yellow banner shows while the OTP
provider is `dev`/`fake`. `SERVICE_COOKIE_SECURE=false` is required for
local HTTP and is refused on any non-loopback bind; in production serve over
HTTPS and keep the default `true`.

### Demo account (skip registration on localhost)

To test every feature without DNS proof or document review, seed a local
demo account directly into your local service database. This is
developer-only: it refuses to run unless `SERVICE_ALLOW_DEMO_SEED=true`,
the OTP provider is `dev`/`fake`, and the host is loopback — it cannot be
triggered remotely or with `resend`/`ses`. In terminal 1, with the same
environment variables as above plus the flag, run once (safe to re-run):

```powershell
$env:SERVICE_ALLOW_DEMO_SEED = "true"
python -m service.seed_demo
```

Then start the service (`SERVICE_OTP_PROVIDER=dev`) and the desktop app,
choose **Already have an account?**, enter `demo@demo.example.com`, request
a login code, and read the code from the service terminal's `DEV OTP` line.
The account is already approved and licensed, so sending is unlocked (use
the `fake` gateway locally).

For a full dashboard dry run, also seed the desktop mock data —
business settings (Demo Business, 300/day cap), three templates
(welcome, newsletter, offer), 425 fictional example.com contacts
across segments, campaigns in completed/scheduled/paused/draft states
with sent/bounced/complained/unsubscribed history, and a suppression
list. It has the same local-only guards and additionally requires the
`fake` gateway and a loopback account service. In terminal 2, with the
desktop environment variables above plus the flag, run once (safe to
re-run; it replaces the previous demo data):

```powershell
$env:SERVICE_ALLOW_DEMO_SEED = "true"
python -m mailer.seed_demo
```

Then start the desktop app and log in as above; the dashboard opens on
today's part-sent campaign. The plain-English client demo click path
is in [docs/DEMO_SCRIPT.md](docs/DEMO_SCRIPT.md). To reset completely,
stop both terminals, delete the demo app-data folder and
`data\service.db`, and re-run both seeds.

### First-run journey

1. **Set up your account** — create an account (name, business name,
   business email, sending domain, what you will send) or request a login
   code for an existing account. Sending stays off until approved.
2. **Enter the code** — read the 6-digit code from the account-service
   terminal's `DEV OTP` line (local) or your inbox (real provider).
3. **Prove you own your domain** — add the DNS TXT record shown
   (`_claims-mailer.<your-domain>`) at your DNS provider, then re-check.
4. **Verification outcome** — low risk: approved and licensed. Grey zone:
   "being reviewed", with uploads for the four documents (government ID,
   business registration, authorisation proof, sample email). An owner
   reviews them in `/admin`; no licence until approved.
5. **Sending settings + SES wizard** — business details, from/reply-to,
   postal address, daily cap, then the guided SES setup (`/ses-setup/1`…`6`):
   region, sending subdomain and SPF record, test inboxes, the
   production-access request text for Amazon, a least-privilege IAM policy
   (`ses:SendEmail`), credentials, and a simulator test against Amazon's
   test addresses. On the `fake` gateway the simulator step records success
   locally.
6. **Template → list → review → schedule** — create a template with
   personalisation such as `{{first_name}}`, import a CSV/XLSX contact list
   (duplicates, invalid and suppressed addresses are filtered and reported),
   review exactly what will be sent to how many people, and schedule. Sends
   are paced across the day under the daily cap; progress is on the
   dashboard, with pause/resume and needs-review handling.

## Account-service environment variables

| Variable | Required | Meaning |
|---|---|---|
| `SERVICE_APP_SECRET` | yes | Service secret, at least 32 characters. Use a long random value in production. |
| `SERVICE_ADMIN_TOKEN` | yes | Owner admin sign-in token, at least 24 characters. |
| `SERVICE_OTP_PROVIDER` | no (default `fake`) | `dev` (code in terminal, localhost only), `fake` (codes in memory, tests), `resend`, or `ses` (real email). `dev`/`fake` refuse a non-loopback bind. |
| `SERVICE_OTP_API_KEY` | for `resend` | Resend API key. Env only, never in code. |
| `SERVICE_OTP_FROM_ADDRESS` | for `resend`/`ses` | Verified sender address for OTP email, e.g. `codes@accounts.example.com`. |
| `SERVICE_OTP_REGION` | for `ses` | SES region, e.g. `ap-south-1` (`AWS_REGION` accepted as fallback). |
| `AWS_ACCESS_KEY_ID` / `AWS_SECRET_ACCESS_KEY` | for `ses`, optional | Set both, or neither to use the server IAM role. Setting only one is a startup error. |
| `SERVICE_DATABASE_PATH` | no (default `./data/service.db`) | SQLite file for accounts/licences/audit. |
| `SERVICE_HOST` / `SERVICE_PORT` | no (default `127.0.0.1` / `8100`) | Bind address and port. |
| `SERVICE_COOKIE_SECURE` | no (default `true`) | Set `false` only for local HTTP testing; refused off loopback and in production. |
| `SERVICE_ENV` | no | Set `production` on the real service: `dev`/`fake` OTP, insecure cookies and placeholder/example secrets are then refused at startup, even on a loopback bind behind a reverse proxy. Placeholder secrets are also refused whenever the provider is `resend`/`ses` or the bind is non-loopback; the `test-...-for-localhost-only` values above work only on loopback with `dev`/`fake`. |
| `SERVICE_PRODUCT_NAME` | no (default `Claims Mailer`) | Display name in OTP email. |
| `PYTHONPATH` | yes, from source | Set to `src` so `python -m service` / `python -m mailer.desktop` resolve. |

Desktop-app variables (from source only): `CLAIMS_MAILER_GATEWAY`
(`fake` or `ses`, default `ses`), `CLAIMS_MAILER_ACCOUNT_SERVICE_URL`
(default placeholder `https://accounts.example.com`; empty keeps sending
locked), `CLAIMS_MAILER_APP_DATA` (data folder override),
`CLAIMS_MAILER_NO_BROWSER=1` (don't open a browser; used for smoke
tests). The packaged app ignores `CLAIMS_MAILER_ACCOUNT_SERVICE_URL` and
always uses the built-in account-service URL, so an environment variable
cannot point it at a fake verification service.

### Real OTP email (Resend)

Create a Resend account and an API key (Sending access is enough). First
replace the `test-...-for-localhost-only` `SERVICE_APP_SECRET` and
`SERVICE_ADMIN_TOKEN` values with fresh random ones (placeholder values
are refused once a real provider is selected), then in the service
terminal:

```powershell
$env:SERVICE_OTP_PROVIDER = "resend"
$env:SERVICE_OTP_API_KEY = "re_your_key_here"
$env:SERVICE_OTP_FROM_ADDRESS = "onboarding@resend.dev"
python -m service
```

`onboarding@resend.dev` is Resend's test sender: it delivers **only to the
email address that owns the Resend account**, which is exactly right for
testing OTP into your own inbox. For launch, verify your own sending domain
in Resend (DKIM/SPF DNS records) and set `SERVICE_OTP_FROM_ADDRESS` to an
address on that domain — no code change needed. Restart the service after
changing variables; they only take effect at startup.

### Real OTP email (SES alternative)

Set `SERVICE_OTP_PROVIDER=ses`, `SERVICE_OTP_FROM_ADDRESS` to a verified SES
identity, `SERVICE_OTP_REGION` to its region, and AWS credentials (both key
variables or an IAM role). SES sandbox accounts can only email verified
recipients until production access is granted. Full detail: `RUNBOOK.md`
section 14.

## Tests and verification

```powershell
$env:PYTHONPATH = "src"   # bash: export PYTHONPATH=src
python -m pytest          # full suite
```

On Linux/macOS (or anywhere `make` exists), the gate every change must pass
with zero warnings:

```bash
PYTHON=.venv/bin/python make check
```

`make check` runs format check, ruff, mypy strict, import contracts, custom
guardrail checks, and the full test suite. Green means all of them passed.
Other targets: `make test-e2e` (Playwright verification driver; one-time
`.venv/bin/python -m playwright install --with-deps chromium`; screenshots
and axe results in `artifacts/`), `make run-service`, `make run` (legacy
single-client shape on the fake gateway — prefer the desktop entry point
above), and `make test-manual` (SES simulator contract test; needs real AWS
credentials, never runs in CI). The scripted proof of the whole desktop
journey over real HTTP:

```powershell
python -m pytest tests/integration/test_desktop_pivot_e2e.py -v
```

## Windows packaging and the download site

PyInstaller cannot cross-compile: the `.exe` bundle and Inno Setup installer
must be built on Windows. The canonical CI workflow is staged at
`packaging/build-windows.yml` and lands at `.github/workflows/build-windows.yml`
once the GitHub App has Workflows permission; until then, build by hand on a
Windows machine per [`packaging/README.md`](packaging/README.md)
(`python -m pip install . ".[build]"`, then PyInstaller with
`packaging\claims-mailer.spec`, smoke-test, then Inno Setup). The v1
installer is unsigned, so SmartScreen warns on first run — verify the
published SHA-256 checksum instead; code signing is first after launch. The
download site lives in `site/` and is launch-gated: no download link goes
live until the repository is private, the real domain is connected, and a
checksum is published (enforced by a check in `make check`).

## Troubleshooting

| Problem | Fix |
|---|---|
| Service exits at startup naming a variable | Set/fix the named variable in the same terminal, then restart. Env vars only take effect at startup and only in the terminal that starts the process. |
| No `DEV OTP` line in the service terminal | You are running old code (pull latest `main`), `SERVICE_OTP_PROVIDER` is not `dev`, or the variables were set in a different terminal than the one running `python -m service`. |
| OTP email never arrives (`resend`) | With `onboarding@resend.dev` the signup email must be the Resend account owner's email. Otherwise verify your sending domain in Resend and use a from-address on it. Check spam; codes expire after 10 minutes. |
| Admin sign-in doesn't stick locally | Set `SERVICE_COOKIE_SECURE=false` for local HTTP and restart the service. |
| Port already in use | Another copy is running. Stop it (`Ctrl+C`), or set `SERVICE_PORT` to a free port and point `CLAIMS_MAILER_ACCOUNT_SERVICE_URL` at it. |
| App opens but sending stays off | Expected until the account is verified/licensed and SES is configured. With defaults it points at the placeholder account service — use the local overrides above for testing. |
| PowerShell won't activate the venv | `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`, then activate again. |
| Wrong Python version errors | The package pins Python `==3.12.*`; recreate `.venv` with `py -3.12` / `python3.12`. |

More operations detail (SES setup, deployment, backup/restore, daily
checks) is in [`RUNBOOK.md`](RUNBOOK.md).

## Repository layout

```
├── README.md                 # this file
├── RUNBOOK.md                # install, SES setup, deploy, operations, OTP/admin (§14–15)
├── HANDOVER.md               # what was built, proven, and not proven
├── AGENTS.md                 # rules for coding agents working in this repo
├── Makefile                  # check, test-e2e, test-manual, run, run-service
├── pyproject.toml            # pinned deps, ruff/mypy/pytest config
├── docs/
│   ├── PRD.md                # product requirements (v3, feature IDs)
│   ├── ARCHITECTURE.md       # design, ports, sending/persistence rules
│   ├── UI_UX.md              # screens, design language, accessibility
│   ├── BUILD_PROMPTS.md      # build slices and completion state
│   └── ADR/                  # recorded decisions
├── src/
│   ├── mailer/               # desktop app: domain / application / infra / web
│   │   └── desktop.py        # desktop entry point (python -m mailer.desktop)
│   └── service/              # account service (python -m service)
├── packaging/                # PyInstaller spec, Inno Setup, staged Windows workflow
├── site/                     # download site (launch-gated)
├── tools/
│   ├── driver/               # Playwright verification driver (screenshots, axe)
│   └── checks/               # custom guardrail checks run by make check
└── tests/                    # unit, property, integration, guardrail canaries
```

Dependencies point inward only (`domain` → `application` → `web`/`infra`),
enforced by import-linter. Only `application/sending.py` may call the mail
gateway, and only `infra/mail/ses_gateway.py` may call SES.

## Contributing

Read [`AGENTS.md`](AGENTS.md), `docs/PRD.md`, `docs/ARCHITECTURE.md` and
`docs/UI_UX.md` before coding — they are authoritative, and the hard rules
there (no comments, no new dependencies without an ADR, invariants above) are
machine-checked. Work in small, single-purpose pull requests against `main`;
`make check` must pass with zero warnings, and user-visible changes ship with
runnable proof (tests, driver run, screenshots). The owner reviews and
merges every PR; never merge your own. Never commit secrets, `.env` files,
or real user data.
