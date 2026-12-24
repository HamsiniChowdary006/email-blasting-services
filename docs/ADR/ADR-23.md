# ADR-23

Decision: identity verification is the primary person check for every
account, superseding ADR-22's grey-zone-only step-up. Flow: register,
email OTP, then Didit hosted ID plus liveness, at most 3 attempts per
account counted server-side, so reinstalling resets nothing. A pass
with a matching name approves a low-risk account once email and
domain proof are verified; grey-zone accounts still need the business
documents and an admin decision, because Didit verifies the person
only. The third failed or expired attempt, a provider
duplicate-identity flag, the same document fingerprint as another
account, a name mismatch, or a provider In Review result moves the
account silently into a hidden human-review queue. The user-facing
API and UI show only a generic verification-in-progress state, never
the review state, reviewer notes, risk score, or attempt internals.
Admin approve verifies; admin reject from human review permanently
bans the identity, which cannot re-register with the same email or
the same document fingerprint. Sending and licence issue stay locked
in every non-approved state.

Didit integration: sessions are created server-side
(`POST https://verification.didit.me/v3/session/`, `x-api-key`
header, workflow id and account id as `vendor_data`); results are
trusted only from the signed webhook (`POST /webhooks/didit`,
HMAC-SHA256 `X-Signature-V2` over canonical JSON or `X-Signature`
over the raw body, 300-second timestamp window, replayed `event_id`
ignored, fail closed when no secret is configured) or from the
authenticated decision fetch. Each created session consumes one
attempt. Behind `SERVICE_IDENTITY_CHECK_ENABLED`; while Didit is
unconfigured in development, manual grey-zone review remains the
fallback, and production refuses to start with the flag on and Didit
values missing or placeholder.

Stored identity data stays minimal: session id, decision, document
type, name-match result, failure-reason codes, duplicate flag, an
HMAC fingerprint of the document number (never the number itself),
and timestamps. No ID images or biometrics are stored. Uploaded
review documents for decided accounts are purged after
`SERVICE_IDENTITY_DOCUMENT_RETENTION_DAYS` (default 30 days, owner
confirmation still open). Every transition and admin action is
audit-logged.

Open confirmations before live use: the Didit workflow configuration
(duplicate-face routing, document coverage for the client's country),
the callback page, document retention period, and who reviews the
hidden queue. The desktop wizard starts the flow through the account
service, opens the hosted check in a new tab, and polls the generic
verification state (ARCHITECTURE 18.9).
