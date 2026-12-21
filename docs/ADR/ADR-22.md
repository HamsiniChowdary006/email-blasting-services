# ADR-22

Decision: grey-zone identity step-up is an internal provider port with a
fake implementation, flagged off by default
(`SERVICE_IDENTITY_CHECK_ENABLED=false`). No real provider client exists
until the owner spike confirms API shapes, webhook signing, retention,
and the client's country/document coverage; bootstrap therefore wires no
provider, and enabling the flag alone fails safe to manual review.

Rules encoded in types and tests: only session ID, decision, document
type, name-match result, and timestamps are stored, never ID images or
biometrics. A provider pass never approves an account; it only replaces
the government-ID upload when the name matches, and the manual business
half (registration, authorisation proof, sample email) plus an admin
decision are still required. A provider failure or expired session never
rejects an account; both fall back to full manual review including the
government-ID upload. Non-grey-zone accounts cannot start a session.
