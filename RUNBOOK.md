# Claims Mailer Runbook

How to install, configure, deploy and operate Claims Mailer. Written so a careful non-expert can follow it step by step. Product behavior is in `docs/PRD.md`; design detail is in `docs/ARCHITECTURE.md`; this file is the operator's path.

Claims Mailer is one Python process (web server plus a background sending worker) with one SQLite database file. It sends at most 300 individual emails a day through Amazon SES, paced across the working day.

## Who does what

Steps marked **Client AWS** need the client's own AWS account and DNS access. Only the client (or someone they authorize in their AWS account) can do them:

- Creating the SES sending identity and publishing DNS records (section 5).
- Requesting SES production access (section 5.4). AWS can take up to 96 hours for a first response, so start this early.
- Creating the IAM credentials the app sends with (section 5.5).
- Owning the server, domain and TLS certificate (section 7).

**The real SES send has not been done yet.** Everything so far is verified against a fake mail gateway and the test suite. The first real send happens when the client completes section 5 and then section 6. Do not skip the simulator checklist in section 6.2 before mailing real recipients.

## 1. Prerequisites

- Python **3.12** exactly (the package requires `==3.12.*`). Check with `python3.12 --version`.
- `git`.
- For real sending later: an AWS account with SES access and control of the sending domain's DNS.
- For deployment later: one small Linux server (1–2 GB RAM is enough) and a domain name for the app, for example `mailer.example.com`.

## 2. Clean-clone setup

```sh
git clone <repository-url> claims-mailer
cd claims-mailer
python3.12 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -e ".[dev]"
PYTHON=.venv/bin/python make check
```

`make check` must finish green (format, lint, strict types, import contracts, custom checks, and the full test suite). If it fails on a clean clone, stop and report the output; do not edit checks to make it pass.

## 3. Create the configuration file

```sh
cp .env.example .env
```

Edit `.env`. Every variable is explained below; the file itself also carries short comments. The app refuses to start if a required value is missing or invalid, and the error names the variable.

### Required settings

| Variable | Meaning |
|----------|---------|
| `SEND_TIMEZONE` | IANA time zone for the sending window, for example `America/New_York` or `Europe/London`. The 08:00–18:00 window is in this zone. |
| `POSTAL_ADDRESS` | The postal address printed in every email footer. US law requires it; the app will not send without it. |
| `COMPANY_NAME` | Registered company name printed in every email footer. |
| `SENDER_ADDRESS` | The From address, on the sending subdomain, for example `hello@send.example.com`. Must belong to the SES-verified identity. |
| `REPLY_TO_ADDRESS` | The real mailbox that receives replies, for example `you@example.com`. |
| `PUBLIC_BASE_URL` | Public HTTPS address of the app with no trailing slash, for example `https://mailer.example.com`. Unsubscribe links are built from it, so it must be the real public address before any real send. |
| `UNSUBSCRIBE_SECRET` | Random secret of at least 32 characters that signs unsubscribe links. Generate one with `.venv/bin/python -c "import secrets; print(secrets.token_urlsafe(48))"`. Changing it later invalidates unsubscribe links in already-sent mail; never change it after the first real campaign. |
| `CLIENT_EMAIL` | The one email address allowed to sign in as the client. Sign-in codes are emailed to it. |
| `SNS_TOPIC_ARN` | ARN of the SNS topic for SES bounce/complaint notifications (section 7.4). Required at startup even though v1 reads bounce rates in the SES console. |
| `AWS_REGION` | Region of the SES identity, for example `us-east-1`. Must match where the identity was verified. |
| `DATABASE_PATH` | SQLite file path, for example `./data/claims-mailer.db`. The folder is created automatically. |

### Optional settings (defaults shown in `.env.example`)

Leave these commented out unless you have a reason to change them: daily cap (300) and campaign maximum (500), sending window (08:00–18:00) and days (Mon–Fri), batch sizes, minimum gap, hourly cap, the new-domain warm-up ramp (keep `RAMP_ENABLED=true` for a new sending domain), retry counts, sign-in code rules, session lifetimes, and backup settings.

Three optional settings matter operationally:

- `COOKIE_SECURE` — keep `true` behind HTTPS. Set `false` only for local HTTP development (section 4). It also controls the Strict-Transport-Security header.
- `ADMIN_PASSWORD_HASH` — Argon2 hash of the developer admin password. Empty disables developer sign-in. Generate one with `.venv/bin/python -c "from argon2 import PasswordHasher; print(PasswordHasher().hash('choose-a-long-password'))"` and paste the whole `$argon2id$...` string. The developer signs in at `/admin` as `developer@<client email domain>` (for example `developer@example.com` when `CLIENT_EMAIL` is `client@example.com`).
- `MAILER_GATEWAY` — `ses` for real sending (the default), `fake` for local runs that record mail in memory and send nothing. `make run` forces `fake`.

AWS credentials are **not** app settings. The SES library reads them from the process environment or the server's IAM role (section 5.5). For a systemd deployment, add `AWS_ACCESS_KEY_ID` and `AWS_SECRET_ACCESS_KEY` lines to the same `.env` file — systemd exports them to the process and the app ignores keys it does not use. For manual runs in a shell, `export` them first.

Never commit `.env`. It is git-ignored; keep it that way.

## 4. Run locally on the fake gateway

```sh
PYTHON=.venv/bin/python make run
```

This starts the app on <http://127.0.0.1:8000> with the fake gateway. For local HTTP, set `COOKIE_SECURE=false` in `.env` first or sign-in cookies will not stick.

Verify:

```sh
curl http://127.0.0.1:8000/healthz
curl -I http://127.0.0.1:8000/login
```

`/healthz` returns JSON like `{"database":"ok","worker_heartbeat_age_seconds":1.2,"license":"active","status":"ok"}`. `"status":"degraded"` means the database is unreachable, the license is suspended, or the worker heartbeat is stale (older than 30 seconds).

One honest limitation: on the fake gateway, sign-in codes are recorded inside the process and are not readable from outside, so a human cannot complete sign-in against a bare `make run`. The sign-in flow is proven by the HTTP integration tests in `make check` and by the verification driver (`make test-e2e`, section 9). Real sign-in codes arrive by email once SES is configured.

## 5. SES setup (Client AWS)

The app guides these same steps in the SES setup wizard at `/ses-setup`: it shows the DNS records with copy buttons, the production-access text with volume derived from the configured daily cap, the least-privilege IAM policy, live identity/DKIM/sandbox/quota checks once credentials are saved, and the simulator test. The console and DNS steps below still happen in the client's AWS account; the wizard verifies them against SES instead of trusting a checkbox.

Do these steps in the client's AWS account, in the region chosen for `AWS_REGION`. Pick the region closest to the recipients' time zone that offers SES sending (for US recipients, `us-east-1` is the usual choice). Everything below happens in that one region.

### 5.1 Verify the sending subdomain identity

Sending uses a dedicated subdomain (for example `send.example.com`) so bulk mail never shares reputation with the client's normal mailbox domain.

1. SES console → **Verified identities** → **Create identity** → **Domain**.
2. Enter the sending subdomain, for example `send.example.com`.
3. Enable **Easy DKIM** with a 2048-bit key.
4. SES shows three CNAME records. Publish all three in DNS exactly as shown. They look like:

   | Type | Host | Value |
   |------|------|-------|
   | CNAME | `<token1>._domainkey.send.example.com` | `<token1>.dkim.amazonses.com` |
   | CNAME | `<token2>._domainkey.send.example.com` | `<token2>.dkim.amazonses.com` |
   | CNAME | `<token3>._domainkey.send.example.com` | `<token3>.dkim.amazonses.com` |

   Use the exact token values from the console. Verification usually completes within an hour; DNS can take longer.

### 5.2 SPF and DMARC records

Publish these TXT records (replace `example.com` with the real domain):

| Type | Host | Value | Purpose |
|------|------|-------|---------|
| TXT | `send.example.com` | `v=spf1 include:amazonses.com ~all` | Authorizes SES to send for the subdomain. |
| TXT | `_dmarc.example.com` | `v=DMARC1; p=none; rua=mailto:dmarc@example.com; fo=1` | DMARC monitoring; reports go to the `rua` mailbox. |

Notes:

- If the domain already has an SPF record on the same host, merge `include:amazonses.com` into it; a host must have exactly one SPF record.
- Start DMARC at `p=none` (monitoring). After 2–4 weeks of clean reports showing DKIM alignment passing, tighten to `p=quarantine`, then `p=reject`.
- DKIM (5.1) is what aligns mail with the From domain for DMARC. The app's Status page checks DKIM through SES; SPF and DMARC are verified by this DNS procedure, not in-app.
- Optional improvement: configure a custom MAIL FROM subdomain (for example `mail.send.example.com`) in the SES identity settings and publish the MX and SPF records SES shows for it. This makes SPF align with the From domain as well. It is not required for v1.

### 5.3 While in the SES sandbox

New SES accounts start in the sandbox: you can only send to verified identities, with low limits. Before production access is granted:

1. Verify `CLIENT_EMAIL` as an email identity (needed to receive sign-in codes).
2. Verify a test inbox you control (needed for section 6.2).

### 5.4 Request production access

SES console → **Account dashboard** → **Request production access**. AWS reviews manually and can take up to 96 hours for a first response. Fill in:

- **Mail type:** Marketing / promotional mail to the company's own prospect and customer list.
- **Website URL:** the client's public website.
- **Use case description** (adapt this text):

  > We send individualized business outreach email to our own prospect and customer list, at most 300 messages per day, paced across business hours. Every message is sent individually (no CC/BCC lists) and contains a one-click unsubscribe link and our postal address. Addresses that unsubscribe, hard-bounce, or complain are added to a permanent suppression list and are never emailed again; suppression is checked both when a list is uploaded and again at send time. We monitor bounce and complaint rates after every campaign and pause sending if bounce rate reaches 5% or complaint rate reaches 0.1%. New sending domains start with a warm-up ramp (50 messages on the first sending day, rising to 300). Recipients who did not opt in are business contacts; every message identifies our company and offers immediate opt-out.

- **Compliance:** confirm you only mail people with a lawful basis, honor opt-outs immediately, and handle bounces/complaints as described.

Until production access is granted, the app's Status page shows "sending approved" as not OK and scheduling stays disabled. That is intentional.

### 5.5 Create least-privilege credentials

Prefer an IAM role attached to the server (EC2 instance role) so no keys exist. Otherwise create a dedicated IAM user with programmatic access and this policy (replace region, account id and identity):

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "SendFromIdentity",
      "Effect": "Allow",
      "Action": ["ses:SendEmail", "ses:GetEmailIdentity"],
      "Resource": "arn:aws:ses:us-east-1:123456789012:identity/send.example.com"
    },
    {
      "Sid": "ReadAccountStatus",
      "Effect": "Allow",
      "Action": ["ses:GetAccount"],
      "Resource": "*"
    }
  ]
}
```

The app uses only these three calls: send one message, read identity verification/DKIM status, and read account production-access status. The wizard's generated policy also scopes `ses:GetEmailIdentity` to the sign-in and test inbox identities so it can verify them; it never creates identities or changes account settings. Put the access key in the deployment `.env` as `AWS_ACCESS_KEY_ID` / `AWS_SECRET_ACCESS_KEY` (section 3), or attach the policy to the server's role. Never reuse personal AWS keys.

## 6. Switch to SES and prove it

### 6.1 Contract test against the SES simulator

Set `MAILER_GATEWAY=ses` in `.env`, make AWS credentials available (section 5.5), then:

```sh
PYTHON=.venv/bin/python make test-manual
```

This sends one rendered message to each SES simulator address (`success@`, `bounce@`, `complaint@`, `suppressionlist@simulator.amazonses.com`). All four tests must pass. A skip means settings or the verified identity are missing; fix that first. Simulator mail does not reach real inboxes; it proves the gateway, headers and identity work end to end.

### 6.2 Tiny simulator campaign checklist

With the app running on SES (`MAILER_LOAD_DOTENV=1 .venv/bin/python -m mailer`, or the deployed service from section 7):

1. Sign in as the client; confirm the sign-in code arrives by email.
2. Open **Status**. All six items should be OK (configuration, sender verified, sending approved, authentication records, worker, last backup). Fix any item that is not OK using its on-screen instruction before continuing.
3. Step 1: save the template, then upload a CSV containing only: your verified test inbox, `success@simulator.amazonses.com`, `bounce@simulator.amazonses.com`, `complaint@simulator.amazonses.com`.
4. Step 2: check the preview shows the footer and unsubscribe link, then schedule.
5. Watch the dashboard until all four are sent. Confirm the test inbox received the message, with the unsubscribe link and postal address in the footer.
6. Click the unsubscribe link in that message and confirm. The address must appear on the Suppression list page.
7. In the SES console, check **Sending statistics / Reputation**: the simulator bounce and complaint should register. In v1 the app does not process these events itself (that is v1.1 feature F-12); the console check is the procedure.
8. Upload the same CSV again: the unsubscribed test address must be reported as skipped (suppressed).

Only after every step passes should a real list be scheduled. Keep the first real campaigns small and the ramp on.

### 6.3 One real send to your own inbox (smoke test)

The simulator proves the gateway; it does not prove real delivery. Before the first real campaign, run exactly one real send to an inbox you own. This needs the account owner's AWS credentials and a verified sending identity; it cannot be run from CI or by anyone without those credentials.

Preconditions: section 6.1 and 6.2 pass; the account verification is approved (sending stays locked until then, including this test); the sending identity is verified with DKIM signing. In the SES sandbox you may only send to verified recipient addresses, so verify your own test inbox as an identity first, or request production access (section 5) before this step.

1. Upload a CSV containing only your own verified test inbox address. No other recipients.
2. Use a plain subject such as `Claims Mailer smoke test` and schedule the campaign.
3. Confirm the dashboard shows the message as sent, then confirm it arrived in your inbox (check spam/promotions too) with the unsubscribe link and postal address in the footer.
4. In the SES console, confirm the send appears in **Sending statistics** and the bounce/complaint rates stay at zero.
5. Click the unsubscribe link, confirm, and check the address appears on the Suppression list page. Re-uploading the same CSV must report it as skipped (suppressed).

Record the date, sending domain, and result in the delivery notes. Only after this passes should a real recipient list be scheduled, starting small with the ramp on.

## 7. Deploy

### 7.1 Server layout

One small VM is enough. Create a dedicated user and directory:

```sh
sudo useradd --system --home /opt/claims-mailer claims-mailer
sudo mkdir -p /opt/claims-mailer /var/lib/claims-mailer/backups
sudo chown -R claims-mailer:claims-mailer /opt/claims-mailer /var/lib/claims-mailer
```

Clone the repository into `/opt/claims-mailer`, create the venv and install as in section 2 (as the `claims-mailer` user). Put `.env` at `/opt/claims-mailer/.env` with production values: `COOKIE_SECURE=true`, `PUBLIC_BASE_URL=https://mailer.example.com`, `DATABASE_PATH=/var/lib/claims-mailer/claims-mailer.db`, `BACKUP_DIRECTORY=/var/lib/claims-mailer/backups`, `MAILER_GATEWAY=ses`, plus the AWS credential lines if not using an IAM role. Restrict it: `chmod 600 .env`.

Only one app process may run at a time; the app takes a file lock next to the database and a second process refuses to start. Never run two copies against one database.

### 7.2 systemd unit

`/etc/systemd/system/claims-mailer.service`:

```ini
[Unit]
Description=Claims Mailer
After=network-online.target
Wants=network-online.target

[Service]
User=claims-mailer
WorkingDirectory=/opt/claims-mailer
EnvironmentFile=/opt/claims-mailer/.env
ExecStart=/opt/claims-mailer/.venv/bin/python -m mailer
Restart=on-failure
RestartSec=5

[Install]
WantedBy=multi-user.target
```

```sh
sudo systemctl daemon-reload
sudo systemctl enable --now claims-mailer
curl http://127.0.0.1:8000/healthz
```

The app binds `127.0.0.1:8000` only; the reverse proxy is the public entry point. Logs go to stdout: `journalctl -u claims-mailer -f`.

### 7.3 Reverse proxy with TLS

Caddy (automatic certificates) — `/etc/caddy/Caddyfile`:

```text
mailer.example.com {
    reverse_proxy 127.0.0.1:8000
    request_body {
        max_size 6MB
    }
}
```

nginx alternative:

```nginx
server {
    listen 443 ssl;
    server_name mailer.example.com;
    # ssl_certificate / ssl_certificate_key from your ACME client
    client_max_body_size 6m;
    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $remote_addr;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
```

The 6 MB proxy cap sits just above the app's own 5 MiB upload limit, so the app's friendly 413 page is what users see. The app also sends security headers itself (CSP, HSTS when `COOKIE_SECURE=true`, framing and referrer policies); the proxy does not need to add them.

### 7.4 SNS topic for bounce and complaint notifications

In v1 the app has no webhook endpoint for SES events (automatic bounce/complaint handling is v1.1 feature F-12, endpoint `/events/ses`). For v1:

1. SNS console → **Topics** → **Create topic** (Standard), name it for example `claims-mailer-events`. Put its ARN in `SNS_TOPIC_ARN`.
2. Subscribe the client's operations mailbox (email protocol) so bounce/complaint notifications are visible.
3. In the SES identity's **Notifications** settings, point bounce and complaint notifications at this topic.

When v1.1 ships, add an HTTPS subscription to `https://mailer.example.com/events/ses`; no other change is needed.

## 8. Daily operations

### 8.1 Status page checks

Open **Status** after every deployment, restart, or configuration change, and before scheduling a campaign. The six items are: configuration valid, sender identity verified, sending approved (production access), authentication records (DKIM), worker heartbeat (stale after 30 seconds), and last backup. Scheduling is disabled while the sender or sending-approved items are not OK. Each item shows a fix instruction; follow it before sending.

### 8.2 Bounce and complaint rate check (required in v1)

After **every** campaign, and daily while a campaign is sending:

1. SES console → **Reputation dashboard** (and **Sending statistics** for counts).
2. Note the bounce rate and complaint rate for the sending identity.
3. Act on these thresholds:
   - Bounce rate above 2%: investigate list quality before the next campaign.
   - Bounce rate at 5% or complaint rate at 0.1%: press **Pause sending** on the dashboard, clean the list (remove stale and role addresses), and resume only with a smaller, cleaner list. These are the app's guard thresholds: the automatic guard (F-13, ADR-21) pauses sending itself when recorded outcomes cross them after 50 outcomes, but bounce/complaint events are not ingested automatically until v1.1 (F-12), so this console check remains required and a human pauses when the console shows a breach the app has not recorded.
   - AWS can pause the account's sending at sustained higher rates (around 10% bounces / 0.5% complaints). Stay well below them.

Hard-bounced and complaining addresses from the console should be treated as dead: do not re-upload lists containing them. Automatic suppression of provider events arrives with v1.1 (F-12).

### 8.3 Needs-review items

If the app cannot be sure a send happened (for example after a crash mid-send), the recipient appears under **Needs review** on the dashboard and is never resent automatically. For each item, decide from evidence (for example, whether the recipient replied, or the SES console shows the message) and press **It was sent** or **Send it again**. When in doubt, choose **It was sent**: a duplicate email is worse than a missed one.

### 8.4 Pause and resume

**Pause sending** stops all sending immediately; **Resume sending** re-plans the remainder across the remaining window — it never sends a burst to catch up. A banner explains pauses caused by a mail-provider configuration problem; fix the Status page item first, then resume.

## 9. Suspend and restore (developer)

1. Open `/admin` and sign in with the developer account (section 3).
2. **Suspend** blocks client sign-in and stops all sending immediately; live sessions are invalidated on their next request.
3. **Restore** re-enables access. Sending resumes on its normal schedule; downtime is re-planned, never burst.

The admin page also shows the audit log (sign-ins, suspensions, campaign actions with masked addresses).

## 10. Backup and restore

The app takes an automatic backup before every database migration into `BACKUP_DIRECTORY`. In v1, ongoing backups are manual (automatic daily backups are v1.1 feature F-14). Take a manual backup at least weekly and before any upgrade:

Online backup (safe while running; SQLite WAL mode):

```sh
sqlite3 /var/lib/claims-mailer/claims-mailer.db ".backup /var/lib/claims-mailer/backups/claims-mailer-$(date +%F).db"
```

Or stop the service and copy the file:

```sh
sudo systemctl stop claims-mailer
cp /var/lib/claims-mailer/claims-mailer.db /var/lib/claims-mailer/backups/claims-mailer-$(date +%F).db
sudo systemctl start claims-mailer
```

Copy backups off the server regularly. The Status page shows the newest backup file it can see.

Restore:

```sh
sudo systemctl stop claims-mailer
cp /var/lib/claims-mailer/backups/<chosen-backup>.db /var/lib/claims-mailer/claims-mailer.db
sudo systemctl start claims-mailer
curl http://127.0.0.1:8000/healthz
```

Then check the Status page and dashboard before resuming any campaign. Note that restoring an older backup also restores the suppression list as of that date; addresses that unsubscribed after the backup would no longer be suppressed. Prefer the newest backup, and re-check recent unsubscribes after a restore.

## 11. Troubleshooting

| Symptom | Likely cause | What to do |
|---------|--------------|------------|
| App exits at startup naming a variable | Missing or invalid `.env` value | Fix the named variable (section 3). The error lists every problem found. |
| Dashboard banner: paused because the mail provider reported a setup problem | SES rejected sends as a configuration error (unverified identity, sandbox, bad credentials) | Open Status, fix the failing item, then Resume. Retries are not consumed by configuration errors. |
| Status: authentication records not OK / DKIM pending | CNAME records missing or not yet propagated | Re-check the three CNAMEs against the SES console (section 5.1); allow up to a few hours for DNS. |
| Status: sending approved not OK | SES production access not granted yet, or sending paused by AWS | Check the SES account dashboard; complete section 5.4. Scheduling stays disabled until approved. |
| Sign-in code never arrives | Wrong `CLIENT_EMAIL`; sandbox (recipient not verified); spam folder; SES paused | Verify the address, check spam, verify the identity in the sandbox (5.3), check Status and the SES console. Codes expire after 10 minutes; request a new one. |
| Too many sign-in attempts | 5 wrong codes lock the account for 15 minutes | Wait for the lockout to pass, then request a fresh code. |
| Status: worker heartbeat stale; `/healthz` degraded | Worker thread stuck or process down | `systemctl status claims-mailer`, read `journalctl -u claims-mailer`, restart the service. In-flight sends become needs-review after restart, never duplicates. |
| Upload rejected: file too large | Request body over 5 MiB | Split the file; lists are capped at 500 valid recipients anyway. |
| Upload rejected: too many valid rows | More than 500 valid recipients | Split the list into campaigns of at most 500. The app rejects rather than truncates. |
| Upload report shows many skipped rows | Duplicates, suppressed addresses, invalid emails, bad `list_type` | Download the skipped-rows CSV from the report and fix the source list. |
| Schedule button disabled | Sender-verified or sending-approved Status item not OK | Fix the Status item first (sections 5.1, 5.4). |
| Emails landing in spam | New domain reputation, list quality, content | Keep the ramp on, shrink early campaigns, check bounce/complaint rates (8.2), confirm DKIM/SPF/DMARC (5.1–5.2). Inbox placement can never be guaranteed. |
| Second process refuses to start | File lock held by the running process | Stop the first process. Never run two copies on one database. |

## 12. Verification commands

| Command | What it proves |
|---------|---------------|
| `PYTHON=.venv/bin/python make check` | Format, lint, strict types, import contracts, custom guardrails, unit/property/integration tests. Must be green before any deployment. |
| `PYTHON=.venv/bin/python make test-e2e` | Playwright verification driver over the v1 features with screenshots and an accessibility scan in `artifacts/`. Needs `.venv/bin/python -m playwright install --with-deps chromium` once. CI runs it on every push. |
| `PYTHON=.venv/bin/python make test-manual` | SES simulator contract test (section 6.1). Needs real credentials; never runs in CI. |
| `.venv/bin/python -m pip_audit` | Known-vulnerability scan of the installed environment. CI runs it on every push and fails on findings. |

## 13. Upgrading

1. Take a backup (section 10).
2. `git pull`, then `.venv/bin/python -m pip install -e ".[dev]"`.
3. `PYTHON=.venv/bin/python make check` — must be green.
4. `sudo systemctl restart claims-mailer`, then check `/healthz` and the Status page. Migrations run at startup and take a pre-migration backup automatically.

## 14. Account service OTP delivery

The account and verification service (`make run-service`, `python -m service`)
emails signup and login codes through the provider selected by
`SERVICE_OTP_PROVIDER`. It refuses to start when the selected provider is
incompletely configured, and the error names every missing variable.

| Provider | Behaviour | Required settings |
|----------|-----------|-------------------|
| `dev` | Localhost testing only. No email is sent: the code is written to the service log (`DEV OTP for a***@example.com: 123456 ...`) and returned as `dev_code` in the signup and login-request API responses. | None beyond the service secret and admin token. `SERVICE_HOST` must stay loopback (`127.0.0.1`, `localhost` or `::1`, the default); the service refuses to start with `dev` (or `fake`) on any other bind, so it cannot be exposed publicly by accident. Never use it in production: anyone who can reach the API can read login codes. |
| `fake` | Records codes in memory; used by the test suite. Same loopback-only startup guard as `dev`. | None. |
| `resend` | Sends real email through the Resend HTTPS API. | `SERVICE_OTP_API_KEY` (Resend API key) and `SERVICE_OTP_FROM_ADDRESS` (sender on a domain verified in Resend, for example `codes@accounts.example.com`). |
| `ses` | Sends real email through Amazon SES (SES v2 `SendEmail`) in our own AWS account. | `SERVICE_OTP_FROM_ADDRESS` (verified SES identity) and `SERVICE_OTP_REGION` (for example `ap-south-1`; `AWS_REGION` is accepted as a fallback). Credentials come from the standard AWS chain: set both `AWS_ACCESS_KEY_ID` and `AWS_SECRET_ACCESS_KEY`, or neither to use the server IAM role. Setting only one is a startup error. |

Example, localhost manual testing (PowerShell):

```powershell
$env:SERVICE_APP_SECRET = "test-secret-for-localhost-only-32chars"
$env:SERVICE_ADMIN_TOKEN = "test-admin-token-for-localhost-only"
$env:SERVICE_OTP_PROVIDER = "dev"
$env:PYTHONPATH = "src"
python -m service
```

Sign up in the desktop app, then read the 6-digit code from this terminal's
`DEV OTP` log line and type it into the code screen.

Example, production with Resend:

```sh
SERVICE_OTP_PROVIDER=resend
SERVICE_OTP_API_KEY=re_replace_with_the_real_key
SERVICE_OTP_FROM_ADDRESS=codes@accounts.example.com
```

Example, production with SES:

```sh
SERVICE_OTP_PROVIDER=ses
SERVICE_OTP_FROM_ADDRESS=codes@accounts.example.com
SERVICE_OTP_REGION=ap-south-1
AWS_ACCESS_KEY_ID=replace-with-the-iam-key-id
AWS_SECRET_ACCESS_KEY=replace-with-the-iam-secret
```

Before the first real send, the sender domain must be verified with the
provider (Resend domain verification, or SES identity plus DKIM; SES sandbox
accounts can only email verified recipients until production access is
granted). A provider rejection is reported to the user only as "Code not
delivered"; the audit log records the provider error code, never the code
itself. Codes expire after 10 minutes (`otp_expiry_minutes`).

## 15. Account service admin UI

The account service has a server-rendered admin area for the owner:
dashboard, all accounts with verification/risk/licence state, the
review queue (grey-zone accounts plus the hidden human-review queue:
document metadata, identity attempt history with provider failure
reasons, duplicate-identity flag, approve/reject with a required
review note), suspend/reactivate, and the audit log. Every decision
goes through the same use cases as the JSON admin API. Grey-zone
approval needs verified email, domain proof and all four documents
(open each from the queue before deciding; viewing is audit-logged);
human-review approval needs verified email and domain proof, and
rejecting a human-review account permanently bans that identity.
Every approval also needs the full verification checklist signed off
with evidence on the account's Activation page (AWS account name,
business-registration match, authorisations including branding, list
source and consent records, sample email, subject line, landing page,
signup form, reply-mailbox test, signed declarations, and mismatch
correction or authorisation). Activation status is recorded exactly
as Pending, Incomplete, Approved or Not Approved in admin; applicants
see only generic verification-in-progress wording. After approval,
record the Activation Notice reference on the same page: no licence
is issued and the desktop SES production-access step stays locked
until Approved plus Activation Notice. The sandbox verified-recipient
test exception still applies before SES production access.
Applicants only ever see a generic verification-in-progress state.
Every action is audit-logged. Nobody is pre-approved, including the
original client.

- Sign in at `/admin` with the `SERVICE_ADMIN_TOKEN` value. The token
  is compared in constant time, sign-in is rate-limited, the session
  cookie is `HttpOnly`/`SameSite=Strict`, and every form carries a
  CSRF token. With no admin token configured the service refuses to
  start; if a deployment somehow has an empty token, `/admin` and the
  JSON admin API refuse with "Admin is disabled".
- Local testing (loopback, plain HTTP): also set
  `SERVICE_COOKIE_SECURE=false`, otherwise the browser will not keep
  the `Secure` session cookie over `http://127.0.0.1:8100`. Example:
  `SERVICE_OTP_PROVIDER=dev`, `SERVICE_COOKIE_SECURE=false`, then open
  `http://127.0.0.1:8100/admin`. A banner shows while the OTP provider
  is `dev` or `fake` (test mode, no real email).
- Production: set `SERVICE_ENV=production`, serve the service over
  HTTPS, keep `SERVICE_COOKIE_SECURE=true`, use long random
  `SERVICE_APP_SECRET`/`SERVICE_ADMIN_TOKEN` values (placeholder and
  example values are refused), and use `resend` or `ses` for OTP
  delivery. `SERVICE_ENV=production` refuses `dev`/`fake` OTP and
  insecure cookies even on a loopback bind behind a reverse proxy. The JSON admin API
  (`/admin/login`, `/admin/review-queue`, ...) is unchanged for
  scripting.


## 16. Identity verification (Didit) and hidden human review

Flow: register, email OTP, then Didit identity verification (ID
document plus liveness), at most 3 attempts per account counted on
the server. A pass with a matching name completes the person check
once email and domain proof are also verified; the account then
waits Pending for the admin verification checklist and approval
(section 15), and a licence only after the Activation Notice. The third failed
attempt, a provider duplicate-identity flag, the same identity
document fingerprint as another account, a name mismatch, or a
provider "In Review" result moves the account silently into the
hidden human-review queue in section 15; the applicant sees only
"verification in progress" and sending stays locked. Approving there
verifies the account; rejecting permanently bans the identity, which
cannot re-register with the same email or the same document.

Setup, in order:

1. In Didit, create the application and a workflow with ID document
   verification, liveness, face match, and duplicate-face detection
   routed to Review. Note the workflow UUID.
2. Create a webhook destination for `status.updated` events pointing
   at `https://<account-service>/webhooks/didit` and copy its signing
   secret. The receiver verifies the HMAC signature
   (`X-Signature-V2` canonical JSON or `X-Signature` raw body) and a
   300-second timestamp window, ignores replayed `event_id` values,
   and refuses everything while no secret is configured.
3. Set `SERVICE_IDENTITY_CHECK_ENABLED=true`,
   `SERVICE_DIDIT_API_KEY`, `SERVICE_DIDIT_WORKFLOW_ID`,
   `SERVICE_DIDIT_WEBHOOK_SECRET` (and optionally
   `SERVICE_DIDIT_CALLBACK_URL`) in the service environment only.
   Never put these in the desktop app or the repository. With
   `SERVICE_ENV=production` the service refuses to start if identity
   checks are on and any Didit value is missing or a placeholder; in
   development an unconfigured Didit falls back to manual review.
4. In the desktop app, the Account page offers "Start identity
   check" when that is the next step, opens the hosted Didit check
   in a new tab, and updates itself while verification is pending.
   Applicants with no available step see only "Verification in
   progress".
5. Test in the Didit sandbox first: one approved session, one
   declined session repeated to the third attempt (account appears
   in the hidden queue, applicant still sees "in progress"), and a
   replayed webhook (ignored, no second transition in the audit log).

Only minimal identity data is stored: session id, decision, document
type, name-match result, failure-reason codes, duplicate flag, an
HMAC fingerprint of the document number, and timestamps. ID images
and biometrics stay with Didit. Uploaded review documents for decided
accounts are deleted by `POST /admin/documents/purge` once older
than `SERVICE_IDENTITY_DOCUMENT_RETENTION_DAYS` (default 30 days,
UNCONFIRMED — owner to confirm before launch, see
`docs/RELEASE_CHECKLIST.md`; the privacy and verification pages state
30 days, so change the setting and the pages together); run it on a
schedule in production hosting, and verify each run deleted what it
should from the audit log entry the purge writes.

Reviewer and support rules:

- Who reviews the queue is a pending owner decision (owner,
  co-founder, or both); whoever holds the admin token is a reviewer,
  so issue it only to confirmed reviewers.
- Approve verifies the account and makes it licence-issuable; reject
  from human review permanently bans the identity. A duplicate-identity
  flag means the same person already has an account: review that
  account, never grant fresh attempts on a second one.
- Never tell an applicant a human reviewed them, which check failed,
  or how many attempts they have used. Support replies use only the
  generic wording the site uses: additional verification or review may
  be required, verification is in progress, or verification could not
  be completed. The public disclosure is `site/terms.html`,
  `site/privacy.html` and `site/verification.html`; `make check`
  rejects review-mechanics language on the site.

### 16.1 Review SOP, outcome reasons and log retention

For every account needing additional verification or review, work this
list in order and record the outcome in the admin audit log:

1. Completeness: identity result, business registration, authorisation
   to act for the business, domain proof, AWS account name, list source
   and consent records, sample email with subject, landing page and
   forms, and a working reply mailbox are all present.
2. Consistency: legal name matches across the identity document, the
   signed declaration (real legal name, e-sign audit certificate
   received) and the AWS account; business name, domain and sender
   identity agree; any mismatch is corrected or authorised and
   evidenced by the applicant before approval.
3. Independent verification: check the business against public
   registries and records, and verify contact details obtained
   independently of the applicant, not only details the applicant
   supplied. Branding of any third party (government, postal service,
   courier, other organisation) needs written authorisation on file
   before the account is approved.
4. Timing: decide within 7 business days of a complete submission. If
   the submission is incomplete or inconsistent, send one cure notice
   naming what is missing and allow 14 calendar days; sending stays
   locked and the 7-business-day clock runs from completeness.
5. Outcome notice: tell the applicant the outcome in writing with the
   reason category only (incomplete information, inconsistent details,
   identity or name mismatch, business or domain authority not shown,
   list source or consent not shown, sample content or branding not
   authorised, AWS account mismatch, suspected fraud or
   impersonation). Never disclose detection methods, thresholds, or
   that a person reviewed the account; the terms promise the reason
   category, not the mechanics.
6. Evidence: keep the checklist result, decision, reason category and
   reviewer in the audit log. Uploaded documents follow the 30-day
   purge above; audit logs (account, verification, upload and campaign
   events on the service and in the desktop app) are pruned in code to
   24 months on every append (`mailer.domain.retention`), so no manual
   log deletion is needed. The permanent-ban fingerprint is not an
   audit log and is kept to enforce the ban.
7. Data export and account end: contacts, campaigns and the suppression
   list export from the desktop dashboard ("Your data") and the
   suppression page. After an account ends the customer has 30 days to
   export; then account data may be deleted subject to the 24-month
   log retention and the permanent-ban record.

## 17. Account service database (Postgres / Supabase)

By default the account service uses a local SQLite file
(`SERVICE_DATABASE_PATH`, default `./data/service.db`). That is the
local development setup and needs no database server.

For hosting, set `SERVICE_DATABASE_URL` in the host environment (for
example the Render service's environment settings) to the Postgres
connection string from Supabase: project `claims-mailer-accounts`,
session pooler, with `?sslmode=require` at the end. The URL contains
the database password, so it goes only in the host environment:
never in the repository, a chat, a screenshot, or the desktop app.

Rules the service enforces at startup (it refuses to start and names
the problem instead of guessing):

- Set `SERVICE_DATABASE_URL` or `SERVICE_DATABASE_PATH`, never both.
- The URL must be a complete `postgresql://` connection string with
  user, password, host and database name.
- A remote database must use `sslmode=require` (or `verify-ca` /
  `verify-full`); production requires a strong sslmode even on
  loopback, and placeholder passwords are refused outside loopback
  development.
- The demo seed (`service.seed_demo`) refuses to run while
  `SERVICE_DATABASE_URL` is set, so demo data cannot reach Postgres.

On first start against a fresh Supabase project the service creates
its tables and any later-added columns automatically, in one
transaction; restarts change nothing. No manual SQL is needed. To
verify the first hosted start, sign up a test account end to end
(signup, OTP, identity check, licence) and check the rows appear in
the Supabase table editor (`accounts`, `otp_challenges`,
`identity_sessions`, `licenses`, `audit_log`).

Rollback: before real accounts exist, unset `SERVICE_DATABASE_URL`
and the service returns to the local SQLite file (Postgres rows are
not copied back). After launch, Postgres is the record: restore from
a Supabase backup instead of switching variables, and rotate the
database password in Supabase if the connection string was ever
shared anywhere it should not have been.

## 18. Hosting on Render (account service and download site)

`render.yaml` at the repository root is a Render Blueprint declaring two
services. This section is the operator procedure for creating them; the
Blueprint itself deploys nothing until a human creates it in Render and
fills the dashboard-only values. `make check` verifies the Blueprint
fields, the env var names, and that no secret value is committed
(`tools/checks/render_blueprint.py`).

| Service | Render type | What it serves |
|---------|-------------|----------------|
| `claims-mailer-accounts` | Web service, Python, Singapore region, free plan | The account and verification service (`python -m service`), health check `GET /healthz` |
| `claims-mailer-download-site` | Static site, publish path `./site`, no build step | The download site pages with the security headers from `site/_headers` repeated as Blueprint headers |

Build and start for the account service: `pip install .` then
`python -m service`. `PYTHON_VERSION` is pinned to a full 3.12.x version
in the Blueprint because the package requires Python `==3.12.*` and
Render's current default interpreter is newer. Templates and static
files ship inside the installed package (`[tool.setuptools.package-data]`
in `pyproject.toml`); without that the admin UI would fail to start.
Render injects the listen port as `PORT` and routes traffic to it; the
service binds `SERVICE_HOST=0.0.0.0` and reads `PORT` when
`SERVICE_PORT` is unset (locally it still defaults to `127.0.0.1:8100`).
Auto-deploy is off in the Blueprint: deploys are manual in the dashboard
until the owner turns it on after the first verified deploy.

Health semantics, stated plainly: the account service `GET /healthz`
returns `{"status": "ok"}` whenever the process is up. It is not a
database or provider probe. A fresh service reporting ok still proves
real things, because startup refuses to run on invalid configuration
and creates the database schema before serving (section 17): config
valid, database reachable at boot, schema present. It does not prove
the database is still reachable an hour later, or that OTP email or
Didit works; the checklist in 18.7 proves those. (The desktop app's
`/healthz` is a different, richer endpoint; do not confuse them.)

### 18.1 Decisions still open (UNCONFIRMED defaults)

The Blueprint encodes defaults so it can be created, not decisions the
owner has made. Confirm each before pointing users at the services:

1. **Subdomain names.** `accounts.agentsforyou.co` for the account
   service (already the desktop app's built-in
   `DEFAULT_ACCOUNT_SERVICE_URL`) and `downloads.agentsforyou.co` for
   the download site are UNCONFIRMED config defaults. Custom domains
   are deliberately not declared in `render.yaml`; `make check` rejects
   a `domains:` block until the names are confirmed. Note the clash to
   resolve: `site/assets/config.js` currently points the installer
   download base URL at `downloads.agentsforyou.co`, and `site/README.md`
   puts the installer file itself behind that subdomain. If the site
   pages take `downloads.`, the installer file needs a different home
   (for example a path under the site, or the root/`www` for pages and
   `downloads.` kept for the file). Pick one shape, then set DNS (18.5).
2. **Free plan versus always-on.** Default is Render's free web
   service: it spins down after about 15 minutes without traffic and
   the next request waits roughly a minute while it wakes. For one
   client that means the first signup, login code, licence refresh or
   Didit webhook after a quiet spell is slow, and a webhook sender
   with a short timeout may retry (replays are ignored safely,
   section 16). The upgrade trigger is the first real user who is not
   us, or the first time a cold start breaks a verification: move the
   account service to the smallest paid instance (about $7/month,
   always on) in the dashboard; no code or Blueprint change is needed
   beyond `plan:`. The static site does not sleep on either plan.
3. **OTP provider.** Default `SERVICE_OTP_PROVIDER=resend`. The SES
   alternative is a dashboard env change (18.3), not a code change.
4. **Retention days.** `SERVICE_IDENTITY_DOCUMENT_RETENTION_DAYS=30`
   is UNCONFIRMED (section 16); the privacy and verification pages
   state 30 days, so change setting and pages together.
5. **Who holds Render and DNS access.** The domain and DNS sit in the
   co-founder's Spaceship account, and root-domain mail is on Zoho.
   Creating the Blueprint needs the Render account owner; adding the
   DNS records in 18.5 needs Spaceship access from the co-founder.
   Whoever holds `SERVICE_ADMIN_TOKEN` is a verification reviewer
   (section 16).

### 18.2 Environment variables (names only, no values in git)

Set in the Blueprint (non-secret, committed): `PYTHON_VERSION` (3.12.x),
`SERVICE_ENV=production`, `SERVICE_HOST=0.0.0.0`,
`SERVICE_COOKIE_SECURE=true`, `SERVICE_IDENTITY_CHECK_ENABLED=true`,
`SERVICE_IDENTITY_DOCUMENT_RETENTION_DAYS=30`,
`SERVICE_OTP_PROVIDER=resend`.

Generated by Render on first sync: `SERVICE_APP_SECRET`
(`generateValue: true`; nobody needs to know it, and rotating it
invalidates account tokens and licence signing).

Filled in the Render dashboard only (`sync: false`, prompted at
Blueprint creation; never in the repository, a chat, or a screenshot):

| Variable | Where the value comes from |
|----------|----------------------------|
| `SERVICE_DATABASE_URL` | Supabase session-pooler connection string for project `claims-mailer-accounts`, ending `?sslmode=require` (section 17) |
| `SERVICE_ADMIN_TOKEN` | Operator-chosen, at least 24 random characters, recorded in a password manager |
| `SERVICE_OTP_FROM_ADDRESS` | Verified sender for OTP email, for example `codes@accounts.agentsforyou.co` once the name is confirmed |
| `SERVICE_OTP_API_KEY` | Resend API key (only while the provider is `resend`) |
| `SERVICE_DIDIT_API_KEY` | Didit application API key (section 16) |
| `SERVICE_DIDIT_WORKFLOW_ID` | Didit workflow UUID (section 16) |
| `SERVICE_DIDIT_WEBHOOK_SECRET` | Signing secret of the Didit webhook destination (18.4) |

Optional, dashboard only: `SERVICE_DIDIT_CALLBACK_URL` (page Didit
redirects to after the hosted flow) and `SERVICE_PRODUCT_NAME`.
Do not set `SERVICE_DATABASE_PATH` on Render: setting it alongside
`SERVICE_DATABASE_URL` is a startup error, and the local SQLite file
would not survive a redeploy anyway. Do not set `SERVICE_PORT`;
Render's injected `PORT` is the port it routes to.

Production startup refuses placeholder secrets, `dev`/`fake` OTP, and
insecure cookies, and with identity checks on it refuses to start
while any Didit value is missing. So create the Didit application,
workflow and webhook destination (18.4) before the first deploy, or
temporarily set `SERVICE_IDENTITY_CHECK_ENABLED=false` in the
dashboard for a first boot and turn it back on once Didit exists.

### 18.3 OTP provider: Resend default, SES alternative

Resend: verify the sending domain in Resend (it shows DKIM/SPF DNS
records to add at Spaceship; these are new records on the sending
subdomain, not edits to the Zoho root records), then set
`SERVICE_OTP_API_KEY` and `SERVICE_OTP_FROM_ADDRESS`. SES instead: set
`SERVICE_OTP_PROVIDER=ses`, `SERVICE_OTP_FROM_ADDRESS` to a verified
SES identity, `SERVICE_OTP_REGION` (for example `ap-south-1`), and
both `AWS_ACCESS_KEY_ID` and `AWS_SECRET_ACCESS_KEY` for a
least-privilege IAM user in our own AWS account; remove the Resend
key. Either way the sender must be verified before the first code is
requested, and an SES sandbox account can only email verified
recipients until production access is granted (section 14).

### 18.4 Didit webhook registration

In Didit, create the webhook destination for `status.updated` events
pointing at `https://<account-service-host>/webhooks/didit` — the
Render `onrender.com` hostname first, then the confirmed custom
domain once DNS is live. Copy its signing secret into
`SERVICE_DIDIT_WEBHOOK_SECRET` in the dashboard; the receiver verifies
the HMAC signature and timestamp window, ignores replayed event ids,
and refuses everything while no secret is configured (section 16).
Changing the hostname later means updating this destination, or
verification results stop arriving.

### 18.5 Custom domains and DNS (Spaceship, co-founder access)

Only after the names in 18.1 are confirmed:

1. In Render, open each service, Settings, Custom Domains, and add the
   hostname (`accounts.` for the account service, the chosen site
   hostname for the static site). Render shows the exact DNS target
   for each and provisions the TLS certificate once DNS resolves.
2. In Spaceship DNS for `agentsforyou.co` (co-founder's account; get
   access or have him add the records), add one record per hostname
   exactly as Render shows it. For a subdomain this is a `CNAME`
   record: host `accounts`, value the Render target hostname Render
   displays for that service. Same shape for the site hostname. Use
   the targets from the dashboard at that moment; do not copy targets
   from this file or from another service.
3. Do not touch the root-domain records: Zoho mail (MX, SPF, DKIM,
   DMARC on the root) and the existing `send.` SES records stay as
   they are. These steps only add new subdomain CNAMEs. If a record
   for the same host already exists, stop and resolve that first
   instead of adding a second one.
4. Wait for Render to show the domain verified and the certificate
   issued, then re-run the 18.7 checklist against the custom domain,
   update the Didit webhook destination (18.4), and confirm the
   desktop app's built-in account URL matches the final hostname
   before any installer is handed out.

### 18.6 Download site shape

The Blueprint's static service publishes `site/` as-is; the security
headers are declared in the Blueprint because Render does not read
`site/_headers` (that file is for the Cloudflare Pages shape in
`site/README.md`, which remains an undecided alternative — pick one
host for the pages, not both). The installer file is never committed
and is not served from this repository on either shape; where it
lives is part of the 18.1 naming decision. Publishing the site does
not enable the download: the gate in `site/assets/config.js`,
`site/release-manifest.json` and `docs/RELEASE_CHECKLIST.md` (private
repository first) still applies, and `make check` enforces it.

### 18.7 First-deploy verification checklist

In order, against the `onrender.com` hostnames first, then again
against the custom domains:

1. Create the Blueprint from this repository in Render, fill every
   `sync: false` value (18.2), and deploy both services manually.
2. Account service logs show a clean start (no configuration error
   naming a variable), and `GET /healthz` returns `{"status": "ok"}`.
   Remember the free plan sleeps: the first request after 15 quiet
   minutes taking about a minute is expected, not a failure.
3. Schema creation: the Supabase table editor shows `accounts`,
   `otp_challenges`, `documents`, `audit_log`, `identity_sessions`,
   `identity_attempts`, `webhook_events` and `licenses` (section 17).
4. Signup and OTP: sign up a test account from the desktop app (or
   the API), confirm the code arrives by email from the configured
   sender, and verify the email. Check spam before blaming the
   provider; codes expire after 10 minutes.
5. Didit sandbox session: start the identity check for the test
   account, complete the hosted flow in the Didit sandbox, and
   confirm the account state moves without manual database edits.
6. Webhook replay: resend the same Didit webhook event (Didit
   dashboard resend, or a captured signed payload) and confirm the
   audit log shows no second transition.
7. Licence: with the test account approved, confirm the desktop app
   receives a licence and sending unlocks; suspend the account in
   `/admin` and confirm it locks again.
8. Download site: pages load over HTTPS, the security headers are
   present (`curl -I`), terms and privacy pages are reachable, and
   the download button is still disabled while the release gate is
   closed.
9. Admin: sign in at `/admin` with `SERVICE_ADMIN_TOKEN`, confirm
   the review queue and audit log render, and confirm there is no
   test-mode banner (the OTP provider is a real one).

### 18.8 Rollback and operations

- Bad deploy: in Render, roll back the account service to the
  previous deploy (free plan keeps only the most recent few), or
  redeploy the last known-good commit. The database is not rolled
  back with the code; schema changes are additive, so older code
  keeps working against a newer schema (section 17).
- Bad configuration: fix the env var in the dashboard and redeploy;
  startup errors name the variable. Rotating `SERVICE_ADMIN_TOKEN`
  takes effect on redeploy and signs out admin sessions. Rotating
  `SERVICE_APP_SECRET` or the Didit webhook secret must be paired
  with the matching change on the other side (18.4).
- Before real accounts exist, unsetting `SERVICE_DATABASE_URL`
  returns the service to a local SQLite file for debugging; after
  launch Postgres is the record and rollback means a Supabase
  restore, not a variable change (section 17).
- Document purge: `POST /admin/documents/purge` deletes decided
  accounts' uploaded documents past the retention period (section
  16). Nothing on Render runs it on a schedule yet; run it manually
  from `/admin` until a scheduled job is added, and check the audit
  log entry each run writes.
- Watch the free-plan limits (instance hours, bandwidth, build
  minutes) in the Render dashboard; hitting one suspends the service
  until the month resets or the plan is upgraded (18.1).
