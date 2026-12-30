# Software Architecture: Claims Mailer

Companion to `PRD.md`. This document says how the system is built and which rules the code structure enforces. Product behavior lives in the PRD; screens live in `UI_UX.md`. Sections 1 to 17 describe the verified sending core and remain in force; section 18 records the desktop pivot (ADR-13) and explicitly marks the single-client hosted assumptions it supersedes.

## 1. Design philosophy

Applied from Lauren Tan's "All Code Is Slop (Except Mine)" and suited to a one-time delivery with no maintenance:

1. **Make mistakes inexpressible.** Prefer a design where a wrong action cannot be written (types, one sending function, a state machine) over a rule that asks people to be careful.
2. **Where a mistake is still possible, catch it with an automated check** that fails the build and says what to do instead.
3. **Prose is the last layer.** Comments are banned; rationale lives in `docs/ADR/` and in names, types and tests.
4. **Keep the repository clean.** Coding agents copy whatever patterns they find, so no workarounds, no dead code, one pattern per problem.
5. **Spend most effort on verification:** run the real app, drive it like a user, keep evidence.

Cost ordering of defenses, cheapest first: structure and types, static analysis, runtime and property verification, prose, human review.

## 2. System context

```
Client browser ──HTTPS──▶  [ Claims Mailer: one process ]  ──▶ Amazon SES ──▶ recipients
Recipient browser ─HTTPS─▶   web + worker + SQLite file          │
Amazon SNS ──HTTPS webhook──▶  (bounces, complaints)  ◀──────────┘
Developer browser ─HTTPS─▶   /admin
```

One process holds the web server and one background worker thread. One SQLite file holds all state. A file lock prevents a second process from starting.

## 3. Stack

Python 3.12, FastAPI with synchronous routes, Jinja2 templates with a small local polling script (`web/static/app.js`) that refreshes the dashboard live region every 15 seconds (no external assets), SQLite via the standard library (hand-written parameterized SQL in repository classes), boto3 (SES v2). Allowed runtime dependencies: fastapi, uvicorn, jinja2, python-multipart, boto3, openpyxl, argon2-cffi, pyotp, cryptography. Dev: pytest, hypothesis, ruff, mypy, import-linter, playwright, mutmut, coverage, pip-audit. Anything else needs an ADR and an update to `ALLOWED_DEPS.txt`, which a check enforces.

Why this shape: fewer dependencies and no ORM means fewer breakages years later; sync code is easier to reason about for crash-safety; SQLite needs no maintenance at 300 emails a day.

## 4. Layers and dependency rules

```
src/mailer/
  domain/         pure logic, no I/O. values, states, scheduler, rendering, tokens, policy, ports
  application/    use cases. importing, campaigns, sending, unsubscribing, events, auth, licensing
  infra/          adapters. db/ (repositories, migrations), mail/ (ses_gateway, fake_gateway),
                  files/ (csv_reader, xlsx_reader), system (clock, rng, secrets)
  web/            FastAPI routes, templates, static (no external assets)
  bootstrap.py    composition root: the only module allowed to import infra and web together
  config.py       typed settings from environment, validated at startup
tests/            unit/ property/ integration/ e2e/ guardrails/
tools/            checks/ (custom lint), driver/ (verification driver)
docs/             ADR/ and the design documents; RUNBOOK.md and HANDOVER.md live at the repo root
```

Enforced with import-linter contracts (build fails on violation):

- `domain` imports nothing from `application`, `infra`, `web`.
- `application` imports only `domain`. It talks to the outside through ports defined in `domain/ports.py`.
- `web` imports `application` and `domain`, never `infra`.
- `infra` imports `domain` and implements its ports.
- `boto3` and `botocore` are imported only in `infra/mail/ses_gateway.py`. `sqlite3` only in `infra/db/`. `openpyxl` and `csv` only in `infra/files/`.
- The directory names double as context for coding agents: if a file does I/O it belongs in `infra`, if it decides something it belongs in `domain`.

## 5. Ports (interfaces defined in domain)

`Clock.now()` returns a timezone-aware UTC `datetime`. `Rng` is seedable randomness for scheduling with inclusive `randint(low, high)`, `uniform(low, high)`, and `shuffled(items)`. `SecretSource` provides `token_bytes(length)` and `numeric_code(digits)`. `MailGateway.send(message)` sends one `OutgoingMessage` and returns a provider message id or a classified send error. `OutgoingMessage` is `RenderedMessage | TransactionalMessage`. `LicenseProvider.status()` returns `active` or `suspended`.

`RenderedMessage` is a frozen value with recipient, sender, reply-to, subject, text body, HTML body, and immutable header name/value pairs. It is constructible only through `render_message` in `domain/rendering.py`: direct construction raises `ProgrammerError`, and the constructor itself rejects a message whose headers or bodies lack the one-click unsubscribe link or whose subject is unsafe.

`TransactionalMessage` is the second `OutgoingMessage` kind, for system mail such as OTP codes that section 8 sends through `application/sending.py` as a transactional category. It is a frozen value with recipient, sender, reply-to, subject, text body, and an optional HTML body; it has no header field, so it cannot carry the marketing unsubscribe headers or footer. It is constructible only through `build_transactional_message` in `domain/transactional.py`: direct construction raises `ProgrammerError`, and the builder returns a typed `TransactionalFailure` for an empty or unsafe subject (any control character, including CR/LF header injection), an empty text body, an empty HTML body when one is supplied, or an address that `email_address` rejects. The builder strips the subject and stores the normalized addresses. Marketing mail can never take this path: campaigns send only `RenderedMessage`, whose constructor still requires the unsubscribe link and headers.

Mail gateways (P7a) live in `infra/mail`. `FakeMailGateway` records every message handed to `send` in order, returns deterministic provider ids (`fake-000001`, `fake-000002`, ...), and supports programmed outcomes for tests: a queue of `Ok`/`Err` results consumed in order, persistent per-recipient failures that do not consume the queue, a repeating default result, and simulated crashes before or after delivery (`FakeGatewayCrash`) so crash-safety tests can script an outcome the caller never learns. `SesMailGateway` sends raw MIME built with the standard-library `email` package through SES v2 `send_email`, preserving the `List-Unsubscribe` and `List-Unsubscribe-Post` headers exactly, and maps `MessageId` to `ProviderMessageId`. It classifies failures into `SendError` kinds: throttling, 5xx, network, and unknown provider errors are transient (unknown errors keep the provider code); `MessageRejected` and invalid-address style rejections are permanent, except a rejection reporting an unverified identity or sandbox, which is configuration; credential, identity, suspended, paused, and configuration-set problems are configuration. Its `identity_status` helper wraps `get_email_identity` and returns a typed `Result` of the mapped verification status for status screens. The SES client sits behind a small protocol in the gateway module; `build_ses_gateway` creates the real boto3 `sesv2` client. Tests never call real SES: unit tests use a stub client, and the simulator contract test is marked `manual` and deselected by default.

Rendering (P5) substitutes only the closed placeholder set `{{first_name}}`, `{{last_name}}`, `{{company}}` by plain substitution (never Jinja for client text); unknown or malformed placeholders, an empty subject or body, subject header injection, a missing postal address or company name, and a non-HTTPS unsubscribe URL are typed `RenderFailure` values. The text body ends with the system-owned footer (company, postal address, unsubscribe link) and the HTML body escapes all client text before adding the same footer. Unsubscribe (P6) tokens live in `domain/tokens.py`: URL-safe base64 of `campaign_id:email` plus an HMAC-SHA256 tag, verified in constant time, with no expiry. `application/unsubscribing.py` previews without mutating and unsubscribes idempotently inside one transaction (suppression row plus a masked-email audit entry); the web layer serves the public GET confirm page and POST under `/unsubscribe/{token}`.

Repository ports are `Transactions`, `CampaignRepository`, `RecipientRepository`, `SuppressionRepository`, `TemplateRepository`, `AppStateRepository`, `AuditRepository`, and `ProviderEventRepository`. They are typing protocols in `domain/ports.py`; their records and exact method signatures are defined in section 10. `Transactions.transaction()` begins an immediate transaction, nested use joins the outer transaction, and any exception rolls it back. `RecipientRepository.add_many` is all-or-nothing and sets `campaigns.total`. `transition` and `resolve_needs_review` return false and change nothing when the row is not in the expected state; illegal transitions raise `IllegalTransition` before SQL runs. `claim_due` selects due scheduled recipients from scheduled campaigns ordered by send time then id, rechecks suppression and the daily cap in one transaction, marks suppressed rows without consuming cap, conditionally claims eligible rows, and creates send attempts. `finish_attempt` accepts only an unfinished attempt, otherwise raises `ProgrammerError`; it increments attempts for sent, transient-error, and permanent-error outcomes, but not configuration errors. `reschedule` rewrites `send_at` only for recipients still `scheduled`, which is how re-planning moves sends without reopening the pending-to-scheduled transition. `count_claimed_between(start, end)` counts recipients in `sending`, `sent`, `needs_review`, `bounced`, or `complained` whose `claimed_at` falls in `[start, end)`; the sending engine uses it for the rolling-hour cap and the daily-cap check. Suppressions are never overwritten or deleted, and suppression filtering uses chunks of 500. Repository ports also include `UserRepository`, `OtpChallengeRepository`, and `SessionRepository` (P9), plus the `RateLimiter` port used for login throttling.

Client UI and admin (P10) add four ports. `ImportSkipRepository` persists the per-row skip report (`add_many(campaign_id, rows)`, `list_for_campaign(campaign_id)`) so the report and the skipped-rows CSV survive reloads. `PasswordHasher` (`hash`/`verify`) is implemented with Argon2 in `infra/system/passwords.py`; verification returns false for a mismatch or a malformed stored hash and never raises. `CsvExporter` builds the suppression export (`email,reason,date`), the skipped-rows export (`row,email,reason,detail`), and the downloadable example list in `infra/files/csv_export.py`, the only module allowed to use the `csv` writer; formula-leading cells are neutralized there as well as at import. `IdentityChecker` (`identity_status(address)`, `account_status()`) is implemented by both mail gateways and feeds the status page: the SES adapter maps `get_email_identity` (verification status plus DKIM status) and `get_account` (production access, sending enabled, enforcement status), while the fake gateway reports verified/production values flagged as fake. The use cases live in `application/campaigns.py` (template, upload, review, schedule, pause/resume, cancel, dashboard, needs-review resolution, suppression pages and exports), `application/admin.py` (developer password login with audit-based failure counting and lockout, suspend/restore, admin dashboard), and `application/status.py` (the six-item status checklist). The authentication-records status item is DKIM-based; SPF/DMARC DNS verification is a RUNBOOK procedure (Slice 4), since the standard library offers no DNS TXT lookup the app can rely on.

Authentication (P9) lives in `application/auth.py`. `request_otp` always returns a generic success so the sign-in screen never reveals which addresses are allowed: invalid addresses, unknown or non-client users, a suspended license, an account lockout, the 30-second resend cooldown, and the per-IP request limit (5 per 15 minutes) all produce the same response with no challenge and no email. A live challenge stores only an HMAC-SHA256 hash of the code, keyed from the application secret with domain separation and bound to the user id; the code itself travels through `sending.send_transactional` as a `TransactionalMessage`. A gateway failure still answers generically but is audited with the masked address and provider code. `verify_otp` compares hashes in constant time, counts wrong attempts, consumes expired challenges, and at the attempt limit sets `users.locked_until` and consumes the challenge; the per-IP verify limit is 20 per 15 minutes. Success consumes the challenge, clears the lockout, and creates a session whose raw id is 32 random bytes (URL-safe base64) while only its SHA-256 hash is stored. `validate_session` enforces absolute and idle expiry, deletes the session when the license is suspended, and touches `last_seen_at`. CSRF tokens are HMACs of the current cookie value (the raw session id when signed in, otherwise a pre-auth `mailer_csrf` cookie value), verified in constant time on every state-changing route except the public unsubscribe POST. The rate limiter is an in-memory sliding window in `infra/system/rate_limiter.py`; it is correct only under the single-process deployment of section 2.

Real adapters live in `infra`; tests use fakes. Nothing in `domain` or `application` may read the system clock, call `random`, or sleep. A check enforces it. This is what makes the scheduler and the worker testable with a controllable clock.

Importing (P4) adds the `RecipientFileReader` port: `read(data, limits)` returns a `RawTable` of header strings and numbered raw rows, or a typed `ImportFailure`. The CSV reader (encodings UTF-8 with BOM, CP1252, then Latin-1; delimiter sniffed among comma, semicolon, tab, pipe) and the XLSX reader (first sheet, read-only, formula cells read as text) live in `infra/files`. `application/importing.py` owns the decisions: header normalization, the required `email` column, field cleaning with formula neutralisation, per-row skip reasons (invalid email, duplicate, suppressed, invalid list type, field too long, malformed row), suppression filtering, and the caps (file bytes, row count, field length, and rejection when valid rows exceed 500). Its `ImportReport` carries kept `NewRecipient` rows, skipped rows with reasons, and the non-blank row total for the F-03 report screen.

SES setup wizard (D6, ADR-19) adds the `SesSetup` port (`setup_identity_status(identity)`, `setup_account_status()`) and `SesWizardRepository`. The SES adapter implements the port in `infra/mail/ses_gateway.py` only, mapping `get_email_identity` (verification status, DKIM status, Easy DKIM tokens and signing hosted zone) and `get_account` (production access, sending enabled, enforcement status, 24-hour quota, max send rate, sent last 24 hours) to typed snapshots; the configured-credential delegate and the fake gateway implement the same port, the fake flagged as test mode. `application/ses_wizard.py` persists wizard answers and the resume step (migration 0005), derives each step's completion from the live snapshots where SES can answer (identity/DKIM status, inbox verification, sandbox versus production, quota versus the configured daily cap), writes region and IAM credentials through the D2 user-config service and secret store, and runs the success/bounce/complaint mailbox-simulator test through `send_transactional` in `application/sending.py`, recording each kind once so a retry never resends a passed kind. DKIM CNAME records show live tokens once credentials exist and the record pattern before that; SPF and DMARC records are generated from the sending subdomain and business domain. The production-access use-case text derives its volume from the configured daily cap (22 sending days per month), and the generated IAM policy allows only `ses:SendEmail` on the sending subdomain, `ses:GetEmailIdentity` on the subdomain and test inboxes, and `ses:GetAccount`.

`LicenseProvider` is deliberately the single seam for the undecided hosting and license design (PRD D4): v1 reads a database flag toggled from `/admin`; a remote check can replace it later without touching other code.

## 6. Scheduler (pure function, `domain/scheduler.py`)

Signature, in prose: given the recipients still to place, the existing load per day, the current time, the config and an `Rng`, return a plan mapping each recipient to a send time. No I/O.

Rules:

1. **Day allocation.** Starting today (if today is a sending day and enough window remains) and then following sending days, give each day capacity = effective daily cap(day index) minus what is already scheduled that day. Effective cap follows the ramp (section 11). Fill days in order. Leftovers roll forward.
2. **Shuffle** the recipients with the seeded `Rng` so same-domain addresses do not cluster.
3. **Batch sizes.** For a day with n recipients, draw random batch sizes in [MIN_BATCH, MAX_BATCH] that sum to exactly n. If n < MIN_BATCH there is one batch of n. Batch order is random.
4. **Slots.** The usable window (08:00 to 18:00 in SEND_TIMEZONE, or the remainder if starting mid-day, after a small start buffer) is divided into contiguous slots, each proportional to its batch size. DST is handled per local date.
5. **Times inside a slot.** Random offsets, sorted, with MIN_GAP seconds enforced between consecutive emails (subtract the total mandatory gaps from the slot length, sample, sort, add back i times the gap).
6. **Hourly cap.** Verify no rolling hour exceeds MAX_PER_HOUR. If violated, resample (bounded attempts); if still violated, fall back to evenly spaced times with jitter. The function always returns a valid plan.

Invariants checked by property tests for any input: every recipient appears exactly once; times are inside the window; times are strictly increasing within a day with the minimum gap; batch sizes obey the bounds and sum to n; per-day counts never exceed capacity; hourly cap holds; same seed gives the same plan.

P2 defines `SchedulerConfig`, `PlanRequest`, `ScheduledSend`, and `Plan` in `domain/schedule_types.py`; `plan_sends` is the pure public function. It uses a 120-second start buffer, skips today below 600 usable seconds, considers 60 calendar days, and retries randomized day layouts at most 20 times. Capacity includes the daily cap and existing load, real elapsed duration, the minimum gap, and the hourly limit. If randomized layouts fail, a deterministic centred fallback reduces the day allocation until its gap and hourly constraints hold; overflow rolls forward and exhaustion is returned as `unplaced`.

Windows receives IANA time-zone data from `tzdata`. Local window boundaries round-trip through UTC: nonexistent wall times use the first valid instant after the gap and ambiguous wall times use fold zero. The ramp index counts sending days from the first sending day. The hourly and gap constraints cover sends from one planning call; the P7b sending engine enforces the rolling-hour cap against earlier same-day sends at claim time (section 8). The scheduler's hourly check counts sends in a true rolling window `[start, start + 1 hour)`.

## 7. Recipient state machine (`domain/states.py`)

| From | To | Trigger |
|------|----|---------|
| pending | scheduled | campaign scheduled |
| pending | cancelled | draft campaign cancelled or replaced |
| scheduled | sending | worker claims a due recipient |
| scheduled | suppressed | suppression found at send time |
| scheduled | cancelled | campaign cancelled |
| sending | sent | provider accepted the message |
| sending | scheduled | transient error and attempts remain (new retry time) |
| sending | failed | permanent error or attempts exhausted |
| sending | needs_review | startup found a stale "sending" claim |
| needs_review | sent | client says it was sent |
| needs_review | scheduled | client says send again |
| sent | bounced | hard-bounce event |
| sent | complained | complaint event |

Terminal: failed, suppressed, cancelled, bounced, complained. Any other transition is a programming error and raises. The transition table is data, and a test compares it to this document's table, so the diagram cannot silently drift from the code.

## 8. Sending pipeline (`application/sending.py`)

`sending.py` is the only module allowed to call `MailGateway`. OTP emails go through the same module as a transactional category (outside the daily cap, but rate limited). A check enforces this single call site.

Worker loop, one tick every few seconds:

1. If license is suspended, or sending is paused, or the guard has tripped: do nothing.
2. Select recipients with status `scheduled` and `send_at <= now`, oldest first, at most a few per tick.
3. For each: in one database transaction re-check suppression, re-check the daily cap, and change the status to `sending` with an attempt record. This claim happens before any network call.
4. Call the gateway outside the transaction.
5. Record the outcome in a second transaction: `sent` with the provider message id, or retry or failed according to the error class.

Crash safety: at startup, any recipient still `sending` becomes `needs_review`. The app never resends on its own when the outcome is unknown. This trades a rare manual click for a hard guarantee of no duplicates.

Lateness: if the process was down and a send is more than GRACE minutes late, the remaining recipients of that day are re-planned over the remaining window (or the next sending day). No catch-up burst, ever.

Error classes (domain type): transient (throttling, network, 5xx), permanent (invalid address, rejected), configuration (credentials, unverified identity, sandbox). Configuration errors pause all sending and show an explanation; they do not burn retries.

Retry interpretation (P7b): `retry_attempts` counts retries after the first failure, so the default of 3 allows 4 attempts in total. The backoff for a retry is `retry_backoff_minutes[attempt_count]` (2, then 10, then 30 minutes by default), plus up to 120 seconds of `Rng` jitter, clamped into the sending window: a retry moment before today's window moves to today's window start, and a moment at or after the window end or on a non-sending day moves to the next sending day's window start. A transient failure with no retries left, and every permanent failure, finishes the recipient as `failed`. A rendering failure finishes the recipient as `failed` with the render error kind as the error code and never reaches the gateway.

Configuration errors (P7b) finish the attempt back to `scheduled` keeping the original `send_at`, do not increment `attempt_count`, set the global paused flag through `AppStateRepository.set_paused`, and append a `sending_paused_configuration` audit entry carrying the provider error code. Any other recipients claimed in the same tick are released back to `scheduled` with a configuration-error attempt record and no gateway call, so a systemic failure cannot leave recipients parked in `sending`.

Pacing enforcement (P7b): each tick first runs the lateness re-plan, then claims at most `min(tick_limit, MAX_PER_HOUR - count_claimed_between(now - 1 hour, now + 1 second))` recipients; the one-second end nudge makes claims stamped at `now` count against the rolling hour. The re-plan triggers when any scheduled recipient in a scheduled campaign is more than the grace period late; it re-plans today's remaining scheduled recipients with `plan_sends`, using future days' scheduled counts plus today's claimed count as existing load, and staggers any unplaced recipients from the next sending day's window start by the minimum gap so nothing is left in the past. A scheduled campaign whose recipients are all terminal (no `pending`, `scheduled`, `sending`, or `needs_review` rows) becomes `completed`. Transactional mail goes through `send_transactional` in the same module and bypasses the daily cap, the rolling-hour cap, suppression, and pause checks; it exists for one-time codes.

Worker (P7b): `infra/system/worker.py` runs one tick every 5 seconds on a daemon thread, waiting on an event between ticks. It runs startup recovery before the first tick and after any tick exception; the exception boundary logs only the exception type name, never a message that could contain an address or secret. The worker records a heartbeat timestamp from the `Clock` port after each iteration for the health endpoint. The worker receives tick and recovery callables from `bootstrap.py`, so `infra` never imports `application`.

## 9. Compliance machinery

- **Footer and headers are system-owned.** `domain/rendering.py` builds each message from the template body plus a mandatory footer (postal address, unsubscribe link). The edit form cannot touch them. Rendering fails if either is missing, so a code path that skips them cannot send.
- **Headers:** `List-Unsubscribe` (https URL) and `List-Unsubscribe-Post: List-Unsubscribe=One-Click`. A contract test confirms the provider keeps them. From is on the sending subdomain; Reply-To is the client's real mailbox.
- **Unsubscribe token:** URL-safe encoding of the normalized email and campaign id plus an HMAC-SHA256 tag keyed by `UNSUBSCRIBE_SECRET`, compared in constant time. No expiry (unsubscribe links must work forever). `GET` shows a confirm page and changes nothing (mail scanners prefetch links); `POST` unsubscribes and is idempotent and also serves the one-click header.
- **Suppression** is a table keyed by normalized email, reasons: unsubscribed, hard_bounce, complaint, manual. Rows are never deleted by the app.
- **Events webhook:** `POST /events/ses` verifies the SNS signature (certificate host must match the SNS domain pattern, topic ARN must match config), handles subscription confirmation, deduplicates by SNS message id, then applies suppression and state changes. Unverifiable messages get a 4xx and are logged.
- **Auto-pause guard (ADR-21):** the worker evaluates recorded sent/bounced/complained outcomes over a rolling 7-day window before claiming and after each batch. After at least MIN_SAMPLE (50) outcomes, a complaint rate above 0.1% or a bounce rate above 5% sets the paused-by-guard flag, shows the dashboard banner, and appends a `sending_auto_paused_guard` audit entry with counts and rates. Only an explicit client resume clears it, and the window restarts at that resume. Event ingestion (F-12) remains v1.1, so the guard sees only outcomes recorded in the app until then.

## 10. Data model (SQLite, WAL mode, UTC ISO-8601 timestamps)

Domain records are frozen dataclasses. Every datetime is timezone-aware UTC.

| Record | Fields |
|--------|--------|
| `Campaign` | `id: CampaignId`, `created_at: datetime`, `name: str`, `source_filename: str`, `subject_snapshot: str`, `body_snapshot: str`, `status: CampaignStatus`, `total: int` |
| `NewCampaign` | `name: str`, `source_filename: str`, `subject: str`, `body: str`, `created_at: datetime` |
| `NewRecipient` | `email: EmailAddress`, `list_type: ListType`, `first_name: str = ''`, `last_name: str = ''`, `company: str = ''` |
| `Recipient` | `id: RecipientId`, `campaign_id: CampaignId`, `email: EmailAddress`, `first_name: str`, `last_name: str`, `company: str`, `list_type: ListType`, `status: RecipientStatus`, `send_at: datetime | None`, `claimed_at: datetime | None`, `attempt_count: int`, `last_error_code: str | None`, `provider_message_id: ProviderMessageId | None`, `sent_at: datetime | None` |
| `ClaimRequest` | `now: datetime`, `limit: int`, `day_start: datetime`, `day_end: datetime`, `day_cap: int` |
| `ClaimedRecipient` | `recipient: Recipient`, `attempt_id: SendAttemptId` |
| `ClaimOutcome` | `claimed: tuple[ClaimedRecipient, ...]`, `suppressed: tuple[RecipientId, ...]` |
| `TransitionRequest` | `recipient_id: RecipientId`, `expected_from: RecipientStatus`, `to: RecipientStatus`, `now: datetime`, `send_at: datetime | None = None` |
| `AttemptResult` | `attempt_id: SendAttemptId`, `outcome: AttemptOutcome`, `finished_at: datetime`, `next_status: RecipientStatus`, `error_code: str | None = None`, `provider_message_id: ProviderMessageId | None = None`, `next_send_at: datetime | None = None` |
| `Suppression` | `email: EmailAddress`, `reason: SuppressionReason`, `created_at: datetime`, `source_campaign_id: CampaignId | None` |
| `TemplateRecord` | `subject: str`, `body_text: str`, `updated_at: datetime` |
| `AppState` | `paused: bool`, `paused_by_guard: bool`, `license_status: LicenseStatus`, `license_changed_at: datetime | None`, `license_reason: str | None`, `first_send_day: date | None` |
| `AuditEntry` | `id: int`, `at: datetime`, `actor: str`, `action: str`, `detail: Mapping[str, str]` |
| `User` | `id: UserId`, `email: EmailAddress`, `role: UserRole`, `password_hash: str \| None`, `totp_secret: str \| None`, `created_at: datetime`, `locked_until: datetime \| None` |
| `OtpChallenge` | `id: OtpChallengeId`, `user_id: UserId`, `code_hash: str`, `created_at: datetime`, `expires_at: datetime`, `attempts: int`, `consumed_at: datetime \| None`, `last_attempt_at: datetime \| None` |
| `SessionRecord` | `id_hash: SessionIdHash`, `user_id: UserId`, `created_at: datetime`, `last_seen_at: datetime`, `expires_at: datetime` |

The string-valued enum values are `ListType` (`cold`, `opt_in`), `CampaignStatus` (`draft`, `scheduled`, `paused`, `completed`, `cancelled`), `SuppressionReason` (`unsubscribed`, `hard_bounce`, `complaint`, `manual`), `AttemptOutcome` (`sent`, `transient_error`, `permanent_error`, `configuration_error`), `LicenseStatus` (`active`, `suspended`), and `UserRole` (`client`, `developer`).

Repository method signatures:

| Port | Methods |
|------|---------|
| `Transactions` | `transaction() -> AbstractContextManager[None]` |
| `CampaignRepository` | `create(campaign: NewCampaign) -> CampaignId`; `get(campaign_id: CampaignId) -> Campaign | None`; `set_status(campaign_id: CampaignId, status: CampaignStatus) -> None`; `list_recent(limit: int) -> tuple[Campaign, ...]` |
| `RecipientRepository` | `add_many(campaign_id: CampaignId, rows: Sequence[NewRecipient]) -> None`; `get(recipient_id: RecipientId) -> Recipient | None`; `list_for_campaign(campaign_id: CampaignId) -> tuple[Recipient, ...]`; `count_by_status(campaign_id: CampaignId) -> Mapping[RecipientStatus, int]`; `planned_send_times(start: datetime, end: datetime) -> tuple[datetime, ...]`; `schedule(assignments: Sequence[tuple[RecipientId, datetime]]) -> None`; `reschedule(assignments: Sequence[tuple[RecipientId, datetime]]) -> None`; `count_claimed_between(start: datetime, end: datetime) -> int`; `transition(request: TransitionRequest) -> bool`; `claim_due(request: ClaimRequest) -> ClaimOutcome`; `finish_attempt(result: AttemptResult) -> None`; `mark_stale_sending_for_review(now: datetime) -> int`; `resolve_needs_review(recipient_id: RecipientId, to_status: RecipientStatus, now: datetime, send_at: datetime | None = None) -> bool` |
| `SuppressionRepository` | `add(email: EmailAddress, reason: SuppressionReason, created_at: datetime, source_campaign_id: CampaignId | None) -> bool`; `contains(email: EmailAddress) -> bool`; `filter_suppressed(emails: Sequence[EmailAddress]) -> frozenset[EmailAddress]`; `search(query: str, limit: int, offset: int) -> tuple[Suppression, ...]`; `count() -> int` |
| `TemplateRepository` | `get() -> TemplateRecord | None`; `save(subject: str, body_text: str, now: datetime) -> None` |
| `AppStateRepository` | `get() -> AppState`; `set_paused(paused: bool) -> None`; `set_paused_by_guard(paused: bool) -> None`; `set_license(status: LicenseStatus, reason: str | None, now: datetime) -> None`; `set_first_send_day(day: date) -> bool` |
| `AuditRepository` | `append(at: datetime, actor: str, action: str, detail: Mapping[str, str]) -> None`; `recent(limit: int) -> tuple[AuditEntry, ...]` |
| `ProviderEventRepository` | `record(sns_message_id: SnsMessageId, received_at: datetime, kind: str) -> bool`; `mark_processed(sns_message_id: SnsMessageId, now: datetime) -> None` |
| `UserRepository` | `create(email: EmailAddress, role: UserRole, password_hash: str \| None, now: datetime) -> UserId`; `get_by_email(email: EmailAddress) -> User \| None`; `get_by_id(user_id: UserId) -> User \| None`; `set_locked_until(user_id: UserId, locked_until: datetime \| None) -> None`; `set_password_hash(user_id: UserId, password_hash: str \| None) -> None` |
| `OtpChallengeRepository` | `create(user_id: UserId, code_hash: str, created_at: datetime, expires_at: datetime) -> OtpChallengeId`; `latest_for_user(user_id: UserId) -> OtpChallenge \| None`; `record_attempt(challenge_id: OtpChallengeId, attempts: int, last_attempt_at: datetime) -> None`; `consume(challenge_id: OtpChallengeId, consumed_at: datetime) -> None` |
| `SessionRepository` | `create(record: SessionRecord) -> None`; `get(id_hash: SessionIdHash) -> SessionRecord \| None`; `touch(id_hash: SessionIdHash, last_seen_at: datetime) -> None`; `delete(id_hash: SessionIdHash) -> None`; `delete_for_user(user_id: UserId) -> None` |
| `RateLimiter` | `allow(key: str, limit: int, window_seconds: int) -> bool` |
| `ImportSkipRepository` | `add_many(campaign_id: CampaignId, rows: Sequence[SkippedRow]) -> None`; `list_for_campaign(campaign_id: CampaignId) -> tuple[SkippedRow, ...]` |

Migrations are numbered `.sql` files applied in order at startup, each in a transaction, recorded in `schema_migrations`. There are no down-migrations; a pre-migration backup is taken automatically.

| Table | Key columns |
|-------|-------------|
| users | id, email (unique, normalized), role (client or developer), password_hash and totp_secret (developer only), locked_until (migration 0002) |
| otp_challenges | id, user_id, code_hash, created_at, expires_at, attempts, consumed_at, last_attempt_at (migration 0002) |
| sessions | id_hash, user_id, created_at, last_seen_at, expires_at |
| template | singleton row: subject, body_text, updated_at |
| campaigns | id, created_at, name, source_filename, subject_snapshot, body_snapshot, status, total |
| recipients | id, campaign_id, email, first_name, last_name, company, list_type, status, send_at, attempt_count, last_error_code, provider_message_id, sent_at; unique(campaign_id, email) |
| send_attempts | id, recipient_id, started_at, finished_at, outcome, error_code, provider_message_id |
| suppressions | email (primary key), reason, created_at, source_campaign_id |
| provider_events | sns_message_id (unique), received_at, kind, processed_at |
| import_skips | id, campaign_id, row_number, email_text, reason, detail (migration 0003) |
| audit_log | id, at, actor, action, detail_json |
| app_state | singleton: paused, paused_by_guard, license_status, license_changed_at, first_send_day |
| ses_wizard_state | singleton: current_step, region, sending_subdomain, test_inbox, website_url, production_requested_at, simulator success/bounce/complaint timestamps and last error code (migration 0005) |

Campaigns snapshot the template at scheduling time so later edits cannot change a scheduled campaign. All SQL is parameterized; a check rejects any `execute` call whose SQL is not a string literal.

## 11. Configuration and defaults

All settings come from environment variables, parsed into one typed immutable object at startup. Missing or invalid required values stop the app with a message naming the variable. Required (no default, by design): `SEND_TIMEZONE`, `POSTAL_ADDRESS`, `COMPANY_NAME`, `SENDER_ADDRESS`, `REPLY_TO_ADDRESS`, `PUBLIC_BASE_URL`, `UNSUBSCRIBE_SECRET`, `CLIENT_EMAIL`, `SNS_TOPIC_ARN`, AWS region and credentials source.

| Setting | Default |
|---------|---------|
| Daily cap / campaign max | 300 / 500 |
| Window | 08:00 to 18:00 local |
| Sending days | Monday to Friday |
| Batch size | 20 to 150 |
| Minimum gap | 20 seconds |
| Max per rolling hour | 75 |
| Ramp (cap by sending-day index) | 50, 100, 150, 200, 250, then 300; can be disabled |
| Retry attempts / backoff | 3 / 2, 10, 30 minutes |
| Lateness grace | 30 minutes |
| OTP | 6 digits, 10 minute expiry, 5 attempts, 15 minute lockout |
| Session | 60 minutes idle, 8 hours absolute |
| Guard | at least 50 sends; pause at bounce rate of 5 percent or complaint rate of 0.1 percent |
| Recipient data retention | 90 days after campaign completion; suppressions kept forever |
| Audit log retention | 24 months, pruned on append in both the desktop and service audit repositories (`domain/retention.py`); upload and export events are audit-logged without recipient addresses |
| Backups | daily, keep 14 |

These are product choices, not provider-documented limits; they can be tuned without code changes where marked configurable.

## 12. Error handling

Expected failures are typed domain values: frozen `Ok[T]` and `Err[E]` form `Result[T, E]`. `SendError` has an `ErrorClass` of transient, permanent, or configuration, plus a code and message. The typed identifiers in `domain/values.py` are `UserId`, `OtpChallengeId`, `CampaignId`, `RecipientId`, and `SendAttemptId` over `int`, and `ProviderMessageId`, `SnsMessageId`, and `SessionIdHash` over `str`.

`EmailAddress` construction returns `Result[EmailAddress, EmailRejection]`. It strips outer whitespace, rejects header-injection characters, internal whitespace and other control characters, and non-ASCII input. Valid addresses are lowercase ASCII, at most 254 characters with a local part of at most 64 characters. The local part permits only letters, digits, dots, and the specified unquoted mailbox punctuation; dots cannot lead, trail, or repeat. The domain has at least two labels, labels are 1 to 63 letters, digits, or hyphens without leading or trailing hyphens, and the final label is not all digits. IP literals and trailing dots are invalid. Normalization is idempotent.

Exceptions are only for programmer errors: `ProgrammerError` is the base and `IllegalTransition` is raised by the recipient state machine. Bare `except` and `except Exception` are banned except in two allow-listed places: the worker's top-level loop (log, back off, continue) and the web layer's last-resort handler (log, show a generic page with a reference id). Every user-facing error maps to a plain-language message defined in one module.

## 13. Observability

JSON logs to stdout, emails masked, one correlation id per request and per send attempt. `/healthz` reports database reachable, worker alive (heartbeat age), license state, and a startup self-check summary (config valid, SES identity verified, sandbox status, DNS checks that can be done). The same data renders on a Status page for the client. Diagnostics export is the same data plus recent error counts, redacted.

The client Status page (P10, `/status`) renders the `application/status.py` checklist: configuration valid, sender identity verified, sending approved (production access and sending enabled), authentication records (DKIM status from the identity check), worker heartbeat age (stale after 30 seconds), and last backup (the newest file in the backup directory; v1 backups are a manual database copy per the RUNBOOK, so "no backup yet" is a fix item, not an error). Each item carries a stable detail key that the web layer maps to plain-language text and a fix instruction; the fake gateway reports its identity and account items as verified with a "test mode" detail. Scheduling from step 2 is disabled while the sender-verified or sending-approved items are not OK.

## 14. Verification strategy (maps to the defense ordering)

1. **Structure:** layers, ports, state machine, mandatory-footer rendering, single send site.
2. **Static analysis:** strict mypy, ruff with banned APIs, import-linter, custom checks in `tools/checks/` (section 15). Each check's message tells the author what to do instead. pip-audit runs in CI against the installed environment and fails on known dependency vulnerabilities; findings are fixed by bumping the pin (ADR-12), not by ignoring advisories.
3. **Runtime verification:** end-to-end scenarios driven through the real web app with a fake gateway and fake clock via `tools/driver`; screenshots saved as evidence. Run it with `make test-e2e` (equivalently `python -m tools.driver`, optionally `--chromium-path <path>`); it exercises every v1 feature ID from PRD Appendix A in one narrative and writes screenshots, downloads and `report.json` (per-feature pass/fail, assertion counts and axe results) under `artifacts/`, exiting nonzero if any feature fails or axe reports a serious or critical violation. Contract tests for the SES adapter using SES simulator addresses (success, bounce, complaint, suppression-list), run manually and marked as such.
4. **Property and stateful tests (hypothesis):** scheduler invariants; CSV and XLSX fuzzing; a stateful machine that performs random sequences of schedule, tick, crash, restart, duplicate event, unsubscribe and checks the three global invariants (no duplicate sends, no suppressed sends, never over cap).
5. **Mutation testing** (mutmut) on `domain/scheduler.py`, `domain/states.py` and `application/sending.py`. Surviving mutants are treated as missing tests.
6. **Prose:** `AGENTS.md`, ADRs, runbook. Smallest layer.
7. **Human and cross-agent review:** every phase is reviewed by a different coding agent than the one that wrote it, using the review prompt.

When any defect is found, the order is: add a check or restructure so it cannot recur, clean up any copies of the bad pattern, add a test that reproduces it. Never fix with a comment.

## 15. Custom checks (`tools/checks/`)

Each prints the file, the line, and what to do instead.

- `no_comments`: fails on any `#` comment except `type: ignore[code]`, `noqa: CODE` and `pragma: no cover`. Message: move the reason into a name, a type, a test, or `docs/ADR/`.
- `single_send_site`: every SES API call (send and read methods such as `get_email_identity` and `get_account`) only in `infra/mail/ses_gateway.py`; gateway calls only in `application/sending.py`.
- `banned_calls`: `datetime.now/utcnow`, `time.time`, `time.sleep`, `random.*`, `print`, `eval`, `exec`, `pickle`, `subprocess`, `os.system`, direct environment reads outside `config.py`. Message names the port to use.
- `sql_literals`: every `execute` or `executemany` first argument must be a string literal.
- `no_safe_filter`: Jinja templates may not use `|safe` or autoescape off.
- `deps_allowlist`: dependencies in `pyproject.toml` must match `ALLOWED_DEPS.txt`.
- `limits`: file under 400 lines, functions under 10 cyclomatic complexity and 5 parameters, no `Any`, no TODO or FIXME.
- Canary tests in `tests/guardrails/` contain a deliberately violating sample for each check and assert it fails, so a guardrail cannot silently stop working.

## 16. Security notes

Sessions are random ids stored hashed (SHA-256 of a 32-byte URL-safe token). Cookies (`mailer_session`, and the pre-auth `mailer_csrf`) are `HttpOnly`, `SameSite=Lax`, `Path=/`, and `Secure` unless `COOKIE_SECURE=false` is set for local HTTP development; the session cookie's `Max-Age` is the absolute session lifetime. CSRF tokens are HMAC-SHA256 values bound to the current cookie value, so a token minted before sign-in cannot be replayed after it; every state-changing route requires one except the public unsubscribe POST, and a guardrail test enumerates the route table and fails if a route loses its CSRF or auth marker (the public exceptions are `/login`, `/login/verify`, `/admin/login`, `/unsubscribe/{token}`, and the unauthenticated `/healthz`; `/admin/login` still requires CSRF, and every other `/admin` route requires a developer session plus CSRF). OTP codes are stored only as HMAC hashes, compared in constant time, limited by attempts, a resend cooldown, an account lockout, and per-IP sliding-window limits; sign-in responses never reveal whether an address is allowed. A suspended license blocks code requests and verification and deletes live sessions on their next validation, so suspension takes effect immediately. The client user is seeded from `CLIENT_EMAIL` at startup; a developer user (`developer@` plus the client email's domain) is seeded only when `ADMIN_PASSWORD_HASH` holds an Argon2 hash, and its stored hash is updated when the setting changes. `/healthz` reports database reachability, worker heartbeat age, license state, and an overall ok/degraded status. Uploads are capped in size and row count, parsed without executing anything, and cell values beginning with `=`, `+`, `-` or `@` are stored as plain text and neutralized in exports. Admin uses Argon2 password hashing in v1; TOTP is added in v1.1. Secrets never appear in logs or diagnostics.

Ship hardening (P13) lives in `web/security.py`. Every response carries security headers from middleware: a same-origin Content-Security-Policy (`default-src 'self'`; `script-src 'self'`; `style-src 'self'`; `img-src 'self' data:`; `object-src 'none'`; `base-uri 'self'`; `frame-ancestors 'none'`; `form-action 'self'`), `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, a Permissions-Policy disabling camera, microphone and geolocation, and `Cross-Origin-Opener-Policy: same-origin`; `Strict-Transport-Security` (`max-age=31536000; includeSubDomains`) is sent only when `COOKIE_SECURE=true`, matching the production HTTPS deployment. The web layer's last-resort error handler applies the same headers itself, because it runs outside the middleware stack; tests assert the headers on HTML, fragment, static, JSON health and 404/500 responses, with HSTS present exactly when cookies are secure. Templates contain no inline styles, scripts or event handlers (the unsubscribe pages link `static/unsubscribe.css`, and the dashboard progress bar is inline SVG geometry rather than a style attribute), so the policy needs no `unsafe-inline`; a test scans the templates to keep it that way. Request bodies are capped before parsing: 5 MiB for `POST /upload` (above the 5,000,000-byte import file cap plus multipart overhead, so a legitimate 500-row file always fits) and 64 KiB for other form posts, enforced by a Content-Length check plus a streaming read guard in the same middleware. Oversized bodies are drained-and-discarded (bounded at 64 MiB, so the client reliably receives the response instead of a reset connection) and answered with the standard 413 error page from `web/messages.py`; no campaign is created and multipart parsing never sees them. Accepted bodies are buffered up to the cap and replayed to the app, after which python-multipart spools file parts as usual; memory use is therefore bounded by the cap regardless of what a client declares.

## 17. Decisions recorded (short ADR list; full files in `docs/ADR/`)

- ADR-1: Single process, SQLite, synchronous code.
- ADR-2: SES on a separate sending subdomain; Reply-To to the client mailbox.
- ADR-3: Needs-review instead of automatic resend after crash.
- ADR-4: Comments banned; rationale in ADRs.
- ADR-5: License behind an interface; mechanism deferred (PRD D4).
- ADR-6: Warm-up ramp on by default.
- ADR-7 to ADR-12: recorded in `docs/ADR/` (ADR-12: dependency security bumps and pip-audit in CI).
- ADR-13: Desktop pivot — standard product, bring-your-own SES, automated verification with grey-zone document review, licence tokens with maximum 48-hour offline grace. Supersedes the single-client hosted model and ADR-5's deferred licensing mechanism.

## 18. Desktop pivot architecture (ADR-13, accepted 2026-12-16)

### 18.1 Components and data flows

```
                        our domain (Cloudflare, free tier)
   ┌──────────────────────────────────────────────────────┐
   │  Download site (static, Pages + R2)                  │
   │  - product page, .exe download, checksums, docs      │
   │  Account & verification service (Workers + D1)       │
   │  - signup, email OTP, automated risk scoring         │
   │  - auto-approve / auto-reject / grey-zone review     │
   │  - login, licence token issue/refresh/revoke         │
   │  - audit log of account events                       │
   └───────────────▲──────────────────────┬───────────────┘
                   │ HTTPS (JSON)         │ download .exe
                   │                      ▼
   ┌───────────────┴──────────────────────────────────────┐
   │  Desktop app (.exe, Windows v1)                      │
   │  - existing FastAPI app + worker, PyInstaller        │
   │  - local UI in embedded window (127.0.0.1 only)      │
   │  - local SQLite in the user's app-data folder        │
   │  - first-run wizard: account, SES setup, template    │
   │  - licence check against account service             │
   └───────────────┬──────────────────────────────────────┘
                   │ user's own AWS credentials (DPAPI-encrypted locally)
                   ▼
             Amazon SES (user's account, user's verified domain)
```

Flows: (1) download installer and checksum from our domain; (2) signup and
verification against the account service over HTTPS JSON; (3) licence token issue
and periodic refresh; (4) SES setup checks from the desktop app directly against
the user's own AWS account; (5) campaign sending from the desktop app through the
existing sending pipeline (section 8) to the user's SES. No flow carries recipients,
templates or SES credentials to our infrastructure.

Superseded by this section: the hosted single-process deployment in section 2 as
the delivery model (the one-process shape survives inside the desktop app), the
client-browser/developer-admin topology, environment-only single-client
configuration in section 11 as the user-facing setup path, and the local database
licence flag as the enforcement mechanism. The layers, ports, scheduler, state
machine, sending pipeline, compliance machinery, data model and checks in sections
4 to 16 are unchanged.

### 18.2 Trust boundaries and where secrets live

- The desktop app is untrusted from the service's point of view: anything shipped
  in the `.exe` can be inspected or patched, so verification, approval and
  revocation decisions live only in the account service. No secret is embedded in
  the app; packaged Python can be unpacked by a determined person, and licence
  gating raises the bar rather than making extraction impossible.
- The account service is trusted for identity and licence state only. It stores
  account records, verification signals and decisions, licence state and an audit
  log. It never receives recipients, templates, campaign content or SES
  credentials, so a service compromise cannot leak user mailing data.
- The user's machine holds campaign data (local SQLite), the licence token, and
  the user's SES secret key encrypted at rest with Windows DPAPI. The local UI
  binds to 127.0.0.1 only; existing session, CSRF and security-header rules
  (section 16) continue to apply to it.
- SES is the user's own AWS account. Domain ownership there is a security control:
  the app pre-checks that the sender belongs to the verified domain, and SES
  enforces it. Abuse liability and sending cost sit with the user's AWS account.
- Grey-zone documents (government ID, business registration, authorisation proof,
  sample email) are the most sensitive data the service handles: access is limited
  to reviewers, every view and decision is audit-logged, and retention is the
  minimum needed to defend the decision. Exact retention period is an open
  decision for D4, flagged rather than guessed here.

### 18.3 Verification states and risk signals

States: `pending_email` (OTP not yet proven), `verification_pending` (email
proven, identity check outstanding), `pending_review` (grey zone, documents
requested or under manual check), `human_review` (hidden queue after failed,
duplicate, mismatched, or provider-review identity checks), `approved`,
`rejected`, `permanently_banned`, `suspended`. Only `approved` accounts receive
licence tokens. There is no pre-approved path for anyone, including the
original client. The user-facing API maps `verification_pending`,
`human_review`, and `permanently_banned` to a generic pending state and never
exposes reviewer notes, risk scores, or attempt internals.

Signals feeding the risk score: email OTP result; domain-ownership proof via a
DNS TXT record we generate; business email matching the sending domain;
disposable-email rejection; domain age and live website presence; impersonation
screening of business and display name against the government/bank/brand
blocklist; optional phone OTP. With identity checks enabled (ADR-23), low risk
routes to `verification_pending` instead of auto-approving: register, email
OTP, then Didit ID plus liveness, at most 3 server-counted attempts per
account. A pass with a matching name completes the person check once email
and domain proof are verified; the account then waits as Pending until an
admin signs off the full verification checklist (AWS account name, business
registration, authorisations including branding, list source/consent,
sample/subject/landing/form, reply mailbox, declarations, mismatch
correction) and approves it. The third failure, a duplicate-identity flag or fingerprint match, a
name mismatch, or a provider In Review result routes silently to
`human_review`, where admin approve verifies and admin reject permanently bans
the identity. High risk still auto-rejects, and the grey zone still requires
manual business-document review before approval — Didit verifies the person
only, so automated checks alone never approve a grey-zone account. With
identity checks disabled or Didit unconfigured in development, low-risk
accounts wait in Pending for the same checklist and admin approval instead of
auto-approving; production refuses the
flag without Didit configuration. Gateway self-defence: rate limits, one
account per verified domain by default, CAPTCHA if abuse appears.

### 18.4 Licence token design

`LicenseProvider` (section 5) remains the single seam in the desktop app; its
implementation changes from a local database flag to remote licence tokens. Tokens
are short-lived signed JWTs issued by the account service only to Approved accounts with a recorded Activation Notice (exact activation statuses Pending/Incomplete/Approved/Not Approved are recorded in service and admin; applicants see generic pending wording),
refreshed online, with a maximum 48-hour offline grace: token lifetime never
exceeds 48 hours, so a suspended or revoked account stops sending within 24 to 48
hours. The sending worker checks licence state exactly as it checks the suspended
flag today (section 8, tick step 1); an expired or revoked licence pauses sending
and shows a plain-language explanation, never a burst on renewal. Token signing
keys live only in the account service; the app holds only the public verification
key, which is not a secret.

### 18.5 Anti-impersonation enforcement points

Screening runs at template save and again at schedule time (a template edited after
approval must not slip through): From display name and template content are matched
against the government, bank and major-brand blocklist, and a match blocks the
campaign unless the account's verified sending domain matches that organisation.
Blocks flag the account for review. The compliance floor is unchanged: mandatory
footer, unsubscribe link and one-click headers, postal address, suppression
re-check at send time, daily cap with ramp, no double-send, crash to needs-review,
downtime re-plan. The invariants in `AGENTS.md` remain verbatim in force.

### 18.6 Build and release pipeline

PyInstaller cannot cross-compile: the Windows `.exe` is built on a GitHub Actions
`windows-latest` runner (free while the repository is public; counts against the
free minutes allowance once private), with Python 3.12 to match `pyproject.toml`.
The bundle must include `src/mailer/web/templates/`, `src/mailer/web/static/` and
`src/mailer/infra/db/migrations/*.sql` as data files, resolved against the bundle
root. Each build smoke-tests the `.exe` (start it, check it stays up) and publishes
a SHA-256 checksum; the installer wraps the onedir bundle. Final verification (D9)
is a clean install on a real Windows machine. The installer is unsigned for v1 with
checksums and SmartScreen guidance on the download page; code signing is the first
post-launch upgrade. PyInstaller is a new dependency: D3 adds it via ADR-13's
recorded decision plus an `ALLOWED_DEPS.txt` entry, pinned in the workflow.

Release blocker: the Muse GitHub App currently lacks the Workflows permission, so
workflow files (including the Windows build workflow and the pending pip-audit/e2e
CI jobs) cannot be pushed by Muse. Unblocking requires the owner to grant
Workflows read/write to the app or paste the workflow via the web editor. The
repository is made private before any download goes live; the download site is the
only public surface.

### 18.7 Account OTP delivery (ADR-20)

Signup and login codes are emailed by the account service through the `OtpMailer` port, selected by `SERVICE_OTP_PROVIDER`: `resend` (stdlib HTTPS), `ses` (boto3 SES v2 in our account), `dev` (localhost only; code logged and returned as `dev_code`, startup refuses a non-loopback bind) or `fake` (tests). Real providers fail closed at startup when key, sender or region is missing. OTP mail is transactional account mail, not campaign mail: it never passes through `application/sending.py`, carries no unsubscribe footer and is outside the daily cap; the `single_send_site` check allows SES calls only in the campaign gateway and in `service/infra/otp_mail.py`. Operator settings are in RUNBOOK section 14.

### 18.8 Account service admin UI

The owner admin surface lives in the account service, not the desktop
app: server-rendered pages at `/admin` (dashboard), `/admin/ui/accounts`,
`/admin/ui/review` and `/admin/ui/audit`, sharing the desktop design
language (`app.css`) without redesigning product screens. Sign-in uses
`SERVICE_ADMIN_TOKEN` (constant-time compare, rate-limited, fail-closed
when unconfigured), an `HttpOnly`/`SameSite=Strict` session cookie and
CSRF tokens on every form, including the pre-auth login form. The review queue lists grey-zone and hidden human-review accounts with
documents, identity attempt history, provider failure reasons, and the
duplicate-identity flag. Review,
suspend and reinstate call the same application use cases as the JSON
admin API, so document completeness, the no-pre-approval rule and audit
logging cannot diverge between UI and API; UI sign-in/out are also
audit-logged. The signed Didit webhook receiver (`POST /webhooks/didit`,
ADR-23) is the one unauthenticated state-changing route besides the public
unsubscribe POST; it verifies the HMAC signature and timestamp, ignores
replayed event ids, and fails closed when no secret is configured. A test-mode banner shows whenever the OTP provider is
`dev` or `fake`. `SERVICE_COOKIE_SECURE=false` exists only for local
HTTP testing and is refused on a non-loopback bind. Operator steps are
in RUNBOOK section 15.

### 18.9 Desktop identity-check launch

The desktop Account page never talks to Didit directly and holds no
Didit secret. It asks the account service to start a session
(`POST /accounts/{id}/identity-check`, account-token authenticated),
validates that the returned start URL is HTTPS on a `didit.me` host
before showing it, and opens it in a new browser tab; the URL is
never stored or logged. Progress comes from
`GET /accounts/{id}/verification`, which returns only a generic
status plus the two actionable next steps
(`identity_check_available`, `documents_required`); hidden
human-review, exhausted-attempt and permanently banned accounts
return neither step, so the desktop can only render the generic
verification-in-progress state for them. The page polls that endpoint
through the local app every 10 seconds while verification is pending
and reloads when the next step changes; approval then flows through
the existing licence refresh. A start refused as already in progress
is shown as the same generic state, never as an error with detail.

### 18.10 Account service database (ADR-24)

The account service stores accounts, OTP challenges, documents, audit
log, identity sessions and attempts, webhook events, verification-checklist
sign-offs, Activation Notices and licences in
SQLite locally (`SERVICE_DATABASE_PATH`, the default) or in Postgres
when `SERVICE_DATABASE_URL` is set in the host environment, which is
how the hosted service uses Supabase through its session pooler with
`sslmode=require`. Setting both variables, a malformed URL, a remote
database without a strong sslmode, or a placeholder password outside
loopback development all refuse startup. One repository layer serves
both backends; `service/infra/postgres_db.py` is the only psycopg
import site and translates the dialect differences (placeholders,
`RETURNING id`, webhook `ON CONFLICT DO NOTHING`), with prepared
statements disabled (`prepare_threshold=None`) so the pooler can move
statements between server connections safely. Schema creation and
additive column migrations run idempotently at startup in one
transaction on both backends. Operator steps are in RUNBOOK
section 17.

### 18.11 Hosting (ADR-25)

The hosted shape is a Render Blueprint (`render.yaml`): the account
service as a Python web service in the Singapore region on the free
plan (`pip install .`, `python -m service`, health check
`GET /healthz`), and the download site as a static service publishing
`site/` with Blueprint-declared security headers, an alternative to
the Cloudflare Pages shape that the owner has not decided between.
Only non-secret configuration is committed, including a full 3.12.x
`PYTHON_VERSION` pin; secrets are dashboard-only `sync: false` values
or Render-generated, and `tools/checks/render_blueprint.py` enforces
the fields, env names, secret handling and the absence of custom
domains while the `accounts.`/`downloads.` names are unconfirmed. The
service binds `0.0.0.0` and reads the host-injected `PORT` when
`SERVICE_PORT` is unset; package data in `pyproject.toml` ships
templates and static files in the installed package. The free plan
sleeps after about 15 idle minutes (roughly a minute to wake); the
recorded upgrade trigger is the first real external user, to the
smallest always-on instance at about $7/month. `/healthz` is process
liveness only: startup proves configuration and schema creation, and
RUNBOOK section 18 carries the env table, DNS procedure, Didit
webhook registration, first-deploy checklist and rollback.
