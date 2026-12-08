# Authorized specification: P3 3b-1 (records and repository ports)

Status: authorized by the project owner. Authoritative for this task. Copy its content into `docs/ARCHITECTURE.md` section 5 (replacing the sentence that defers repository ports) and the record definitions into section 10, then implement it. Use the existing ids and `EmailAddress` in `domain/values.py`, the recipient status enum in `domain/states.py`, and the existing `LicenseStatus` (use their real names). Enum values are exactly the strings stored in the CHECK lists in `0001_initial.sql`.

## Enums (domain/records.py, str-valued Enum)

- `ListType`: COLD='cold', OPT_IN='opt_in'
- `CampaignStatus`: DRAFT='draft', SCHEDULED='scheduled', PAUSED='paused', COMPLETED='completed', CANCELLED='cancelled'
- `SuppressionReason`: UNSUBSCRIBED='unsubscribed', HARD_BOUNCE='hard_bounce', COMPLAINT='complaint', MANUAL='manual'
- `AttemptOutcome`: SENT='sent', TRANSIENT_ERROR='transient_error', PERMANENT_ERROR='permanent_error', CONFIGURATION_ERROR='configuration_error'

## Records (frozen dataclasses; all datetimes timezone-aware UTC)

- `Campaign`: id: CampaignId, created_at: datetime, name: str, source_filename: str, subject_snapshot: str, body_snapshot: str, status: CampaignStatus, total: int
- `NewCampaign`: name: str, source_filename: str, subject: str, body: str, created_at: datetime
- `NewRecipient`: email: EmailAddress, list_type: ListType, first_name: str = '', last_name: str = '', company: str = ''
- `Recipient`: id: RecipientId, campaign_id: CampaignId, email: EmailAddress, first_name: str, last_name: str, company: str, list_type: ListType, status: (recipient status enum), send_at: datetime | None, claimed_at: datetime | None, attempt_count: int, last_error_code: str | None, provider_message_id: ProviderMessageId | None, sent_at: datetime | None
- `ClaimRequest`: now: datetime, limit: int, day_start: datetime, day_end: datetime, day_cap: int
- `ClaimedRecipient`: recipient: Recipient, attempt_id: SendAttemptId
- `ClaimOutcome`: claimed: tuple[ClaimedRecipient, ...], suppressed: tuple[RecipientId, ...]
- `TransitionRequest`: recipient_id: RecipientId, expected_from: (status enum), to: (status enum), now: datetime, send_at: datetime | None = None
- `AttemptResult`: attempt_id: SendAttemptId, outcome: AttemptOutcome, finished_at: datetime, next_status: (status enum), error_code: str | None = None, provider_message_id: ProviderMessageId | None = None, next_send_at: datetime | None = None
- `Suppression`: email: EmailAddress, reason: SuppressionReason, created_at: datetime, source_campaign_id: CampaignId | None
- `TemplateRecord`: subject: str, body_text: str, updated_at: datetime
- `AppState`: paused: bool, paused_by_guard: bool, license_status: LicenseStatus, license_changed_at: datetime | None, license_reason: str | None, first_send_day: date | None
- `AuditEntry`: id: int, at: datetime, actor: str, action: str, detail: Mapping[str, str]

## Ports (typing.Protocol in domain/ports.py; methods exactly as below)

- `Transactions`: `transaction(self) -> AbstractContextManager[None]`
- `CampaignRepository`:
  - `create(self, campaign: NewCampaign) -> CampaignId`
  - `get(self, campaign_id: CampaignId) -> Campaign | None`
  - `set_status(self, campaign_id: CampaignId, status: CampaignStatus) -> None`
  - `list_recent(self, limit: int) -> tuple[Campaign, ...]`
- `RecipientRepository`:
  - `add_many(self, campaign_id: CampaignId, rows: Sequence[NewRecipient]) -> None` (all or nothing; also sets campaigns.total)
  - `get(self, recipient_id: RecipientId) -> Recipient | None`
  - `list_for_campaign(self, campaign_id: CampaignId) -> tuple[Recipient, ...]`
  - `count_by_status(self, campaign_id: CampaignId) -> Mapping[(status enum), int]`
  - `planned_send_times(self, start: datetime, end: datetime) -> tuple[datetime, ...]`
  - `schedule(self, assignments: Sequence[tuple[RecipientId, datetime]]) -> None`
  - `transition(self, request: TransitionRequest) -> bool`
  - `claim_due(self, request: ClaimRequest) -> ClaimOutcome`
  - `finish_attempt(self, result: AttemptResult) -> None`
  - `mark_stale_sending_for_review(self, now: datetime) -> int`
  - `resolve_needs_review(self, recipient_id: RecipientId, to_status: (status enum), now: datetime, send_at: datetime | None = None) -> bool`
- `SuppressionRepository`:
  - `add(self, email: EmailAddress, reason: SuppressionReason, created_at: datetime, source_campaign_id: CampaignId | None) -> bool`
  - `contains(self, email: EmailAddress) -> bool`
  - `filter_suppressed(self, emails: Sequence[EmailAddress]) -> frozenset[EmailAddress]`
  - `search(self, query: str, limit: int, offset: int) -> tuple[Suppression, ...]`
  - `count(self) -> int`
- `TemplateRepository`:
  - `get(self) -> TemplateRecord | None`
  - `save(self, subject: str, body_text: str, now: datetime) -> None`
- `AppStateRepository`:
  - `get(self) -> AppState`
  - `set_paused(self, paused: bool) -> None`
  - `set_paused_by_guard(self, paused: bool) -> None`
  - `set_license(self, status: LicenseStatus, reason: str | None, now: datetime) -> None`
  - `set_first_send_day(self, day: date) -> bool`
- `AuditRepository`:
  - `append(self, at: datetime, actor: str, action: str, detail: Mapping[str, str]) -> None`
  - `recent(self, limit: int) -> tuple[AuditEntry, ...]`
- `ProviderEventRepository`:
  - `record(self, sns_message_id: SnsMessageId, received_at: datetime, kind: str) -> bool`
  - `mark_processed(self, sns_message_id: SnsMessageId, now: datetime) -> None`

## Semantics (document now, implement in later sessions)

- `transition` and `resolve_needs_review` return False and change nothing if the row is not in the expected state. Illegal transitions raise `IllegalTransition` before any SQL runs.
- `claim_due`, in one transaction: select due recipients (status scheduled, send_at <= now, campaign status scheduled) ordered by send_at then id. Suppressed ones become status suppressed and are listed in `ClaimOutcome.suppressed` without counting toward the cap. Stop when the claimed-today count (statuses sending, sent, needs_review, bounced, complained with claimed_at in [day_start, day_end)) reaches day_cap. Claim each by conditional UPDATE and insert a send_attempts row.
- `finish_attempt` is valid only for an attempt whose outcome is still empty (otherwise ProgrammerError). attempt_count rises by 1 for sent, transient_error and permanent_error, not for configuration_error. The application layer chooses next_status.
- `SuppressionRepository` never overwrites or deletes. `filter_suppressed` works in chunks of 500.
- `Transactions.transaction()` is a context manager: begins an immediate transaction, nested use joins the outer one, rolls back on any exception.
- Repositories are not defined for users, sessions or OTP until P9.

## Tests required

- In-memory fake implementations of every Protocol in `tests/fakes` that type-check under mypy strict.
- A test that the enums match the CHECK lists in `0001_initial.sql`.
- A test that records are frozen.
- A test that no port method exceeds 5 parameters including `self`.
- No SQL implementations in this task.

Finish when `make check` passes, then make one commit.
