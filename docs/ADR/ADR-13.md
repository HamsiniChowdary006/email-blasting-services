# ADR-13: Desktop pivot — standard product, bring-your-own SES, automated verification

Status: accepted 2026-12-16 (product owner and co-founder). Supersedes the
single-client hosted delivery model in PRD v2 and the deferred licensing choice in
ADR-5. The compliance invariants in `AGENTS.md` are unchanged and remain in force
verbatim.

## Decision

Claims Mailer becomes a standard product for everyone, not a personalised build for
one client. It is delivered as a Windows desktop application (`.exe`) downloadable
only from our domain, and must be deliverable before 24 December 2026. Users never
see the codebase; the repository is made private before any download goes live.

Each user brings their own AWS SES: they send from their own AWS account and their
own verified domain, following guided in-app setup instructions. We never hold
sending credentials centrally and pay nothing for anyone's sending. SES domain
ownership is a core anti-impersonation control: a user can only send from a domain
they control.

The only cloud component is a small account and verification service plus the
download site, defaulting to Cloudflare Workers + D1 and Pages + R2 on the free tier
(R2 egress is free, so downloads cost ~nothing at launch scale). It handles signup,
automated verification, licence tokens and downloads only. It never sees recipients,
templates or SES credentials; campaigns and data stay on the user's machine. A
hosted piece is required because verification inside the `.exe` could be patched by
a scammer, embedded secrets are extractable, and revocation needs a server.

Verification is automated risk scoring, not manual approval for everyone. Signals:
email OTP, domain-ownership proof via DNS TXT record, business email matching the
sending domain, disposable-email rejection, domain age and live website, and
impersonation screening of the business and display name; phone OTP is optional.
Low risk auto-approves; high risk auto-rejects. Grey-zone accounts are never
approved by automated checks alone: government ID, business registration,
authorisation proof (that the person may act for the business and domain) and a
sample email are checked manually before any licence is issued.

The original client is not pre-approved. He goes through the same verification as
everyone, with no shortcuts; if he lands in the grey zone his documents are checked
properly before a licence, exactly like any other account.

Anti-impersonation guardrails: the sender address must belong to the account's
verified SES domain (SES enforces this; the app pre-checks), and the From display
name and template content are screened against a government, bank and major-brand
blocklist unless the verified domain matches that organisation. Matches block the
campaign and flag the account.

Licensing: short-lived signed licence tokens from the account service, refreshed
online, with a maximum 48-hour offline grace. A suspended account therefore stops
sending within 24 to 48 hours. This replaces the local database flag behind
`LicenseProvider` (ADR-5's deferred mechanism) without changing the seam.

Distribution: the installer is unsigned for v1, published with SHA-256 checksums and
SmartScreen guidance; code signing is the first thing after launch. Packaged Python
can be unpacked by a determined person, so packaging plus licence gating raises the
bar rather than making extraction impossible, and no secrets are embedded in the
app. SES secret keys are encrypted at rest on the user's machine with Windows DPAPI.

Build: PyInstaller cannot cross-compile, so the Windows `.exe` is built on a GitHub
Actions `windows-latest` runner, with a clean-install test on a real Windows machine
for final verification. The build workflow file is currently blocked because the
Muse GitHub App lacks the Workflows permission; unblocking it (granting Workflows
read/write, or the owner pasting the file via the web editor) is a release blocker,
not a later cleanup. PyInstaller is a new dependency and needs an `ALLOWED_DEPS.txt`
entry when packaging lands (slice D3), per the dependency rule.

Out of scope by 24 December: payments, silent auto-update, non-Windows platforms,
paid identity-verification providers (they may later fill the grey-zone step-up
slot), and document-KYC automation.

## Reason

A personalised hosted build for one client does not scale to a product anyone can
use, and hosting sending centrally would put abuse liability and sending costs on
us. Bring-your-own SES puts both on the user's own AWS account and makes domain
ownership do real anti-impersonation work. Automated scoring keeps signup instant
for legitimate businesses while the grey-zone document review keeps the scammer bar
high where signals are ambiguous; exempting the original client would undermine
exactly the trust the gateway exists to create. A 48-hour maximum licence grace
balances offline usability against suspension taking effect within 24 to 48 hours.
The existing verified core (importing, suppression, paced sending, unsubscribe,
templates, OTP auth) is reused unchanged; the pivot changes packaging, identity and
distribution, in slices D1 to D9 (`docs/BUILD_PROMPTS.md`).

## Verification artifacts per slice (Lauren Tan principles, adopted 2026-12-16)

Following the inverse trust pyramid — constraints in code and API design first,
deterministic checks, lint, types and tests next, runtime verification after that,
prose last — each slice carries a named runnable proof, and every correction found
along the way becomes a deterministic check or is eliminated by architecture:

- D1: this ADR and the rewritten PRD/ARCHITECTURE/BUILD_PROMPTS; `make check` green.
- D2: tests proving no single-client value remains reachable; per-user config
  round-trip tests.
- D3: `windows-latest` build workflow producing the `.exe` plus smoke test and
  SHA-256 checksum on every build.
- D4: service tests for auto-approve, auto-reject and grey-zone routing; a test
  that no licence token can be issued before approval, for any account.
- D5: licence-gate tests including 48-hour offline expiry and suspension stopping
  sends within the grace window.
- D6: wizard checks against fake SES identity states; simulator contract test.
- D7: impersonation screening tests, including matching-domain non-blocking cases.
- D8: download page checksum verification against the built artifact.
- D9: clean Windows install end to end with driver screenshots and report.
