# Security audit, 2026-12-30

Scope: the account service, the desktop app, packaging and the download
site, on top of the encrypted-backup slice. This note records what was
hardened in the security-hardening-2 slice and, just as importantly, what
remains open. Nothing below should be read as "the product is secure";
several items need an owner decision before launch.

## Hardened in this slice

- Service outbound fetches: the live-website probe no longer follows
  redirects; the RDAP JSON fetch is HTTPS-only, refuses redirects to
  non-HTTPS, and caps the body at 256 KiB.
- OTP sending is rate-limited per account (60-second cooldown, 5 per
  hour) for delivering providers. The fake/dev providers are exempt
  because they never deliver mail and are refused on a public bind;
  that exemption is deliberate so local development behaviour is
  unchanged. Login requests answer generically even when delivery
  fails or the account is in cooldown, and login verification returns
  one uniform `invalid_code` for missing, expired and wrong codes.
  OTP codes no longer appear in the email subject.
- Document uploads are capped per account: at most 3 per kind and
  30 MiB in total.
- Identity name matching requires at least two name tokens on both
  sides; a single-token name goes to review instead of matching.
- Account authentication returns a uniform 401 for an unknown account
  and for a bad token.
- Issuing or refreshing a licence revokes all prior licences for the
  account. `/license/verify` and `/license/public-key` are rate-limited
  per IP.
- The in-process rate limiter evicts expired keys instead of growing
  without bound. Rejected-webhook audit writes are rate-limited so a
  flood cannot fill the audit table.
- Deeply nested JSON raises no unhandled `RecursionError` on the
  service, webhook, licence-token, backup or account-service-client
  paths. Account and document IDs in service paths are bounded to the
  signed 64-bit range.
- Production configuration now requires `SERVICE_DATABASE_URL`; local
  SQLite is development-only.
- The admin cookie signature is bound to the admin token hash, so
  rotating the admin token invalidates existing admin sessions.
  Admin, account and licence responses carry `Cache-Control: no-store`.
- Desktop: the local web app (desktop mode only, not the hosted
  service) rejects non-loopback `Host` headers and cross-origin POSTs,
  which blunts DNS-rebinding against the loopback server.
- Backup restore deletes `send_attempts` and `import_skips` in foreign
  key order, unions suppressions (existing suppressions are never
  deleted), preserves `sent`/`needs_review` recipient status and
  `claimed_at`, clamps `daily_cap` to 300, rejects a restored config
  that fails impersonation screening, and pauses draft and scheduled
  campaigns.
- CSV imports cap columns at 64; XLSX imports cap scanned rows
  including empty rows and cap columns at 64.
- Licence tokens cap length and bound `iat`/`exp` timestamps before
  conversion. The account-service client caps responses at 1 MiB and
  does not follow redirects, so the bearer token cannot be forwarded
  to another host by a redirect.
- The encrypted-backup envelope is strict: exact field set, integer
  version, and passphrases are capped at 256 characters on both
  export and restore.
- `tools/verify_bundle.py` rejects `.env.*`, `secrets.json`, `*.db`,
  `*.dpapi`, `*.pem`, `*.key` and `*.p12` files and scans bundle
  content for common secret patterns.
- The download site and the Render blueprint send HSTS,
  `object-src 'none'` and a restrictive `Permissions-Policy`; the
  download base URL must be exactly `https://downloads.<domain>`.
- `packaging/build-windows.yml` declares `permissions: contents: read`.
  The live `.github/workflows/build-windows.yml` still needs the owner
  to sync that block, because the app cannot push workflow files. The
  packaging check tolerates exactly that one pending difference and
  nothing else.

## Residual risks and open decisions

- **Unsigned, extractable bundle.** The Windows bundle is not code
  signed and its Python bytecode can be extracted and decompiled by
  anyone who downloads it. Nothing secret may ship inside it; the
  bundle verifier is a guardrail, not a guarantee. Code signing is
  still an owner purchase/decision and remains the first post-launch
  upgrade in the release checklist.
- **Licence public key is not pinned.** The desktop fetches the
  licence public key from the account service instead of pinning a
  key in the build. A compromised or spoofed service response could
  substitute a key. Pinning needs an owner key decision: which key,
  how rotation works, and how old builds keep verifying.
- **Clock rollback and the 48-hour offline window.** Licence expiry
  is checked against the local clock, so rolling the system clock
  back extends offline use. The 48-hour licence lifetime bounds this
  only if the clock is honest. A monotonic or server-anchored check
  is not implemented.
- **Unsubscribe links point at example.com.** Outgoing mail still
  needs a hosted unsubscribe endpoint decision: where it lives, how
  it authenticates the token, and how suppressions sync back to the
  desktop. Until then the one-click unsubscribe story is incomplete
  in production-shaped sending.
- **Local-process session minting.** Any process running as the same
  OS user can read the local database and secret store and mint or
  reuse a local session. The loopback Host/Origin checks stop other
  websites, not other local processes. This is accepted residual risk
  for a single-user desktop app, stated plainly.
- **Render proxy IP handling needs verification.** Per-IP rate limits
  use the direct client address. Behind Render's proxy that may be
  the proxy address for every user, which would make IP limits
  shared and blunt. Verify what the deployed service actually sees
  before trusting IP-based limits; do not blindly trust
  `X-Forwarded-For`.
- **No lockfile with hashes.** Dependencies are pinned by version in
  `pyproject.toml` but there is no hash-locked lockfile, so a
  compromised or typosquatted artifact with the same version would
  not be caught at install time.
- **pip-audit is not in CI.** `pip-audit` is a dev dependency but no
  workflow runs it, so known-vulnerable dependencies would not fail
  a build. Adding it needs the owner to sync a workflow file.
- **Rate limiting is single-process.** Limits live in memory; a
  restart resets them and multiple instances would each have their
  own counters. Fine for one small Render instance, not a defence in
  depth.
- **OTP cooldown exemption for fake/dev providers** is safe only
  while configuration keeps refusing those providers on a public
  bind. That refusal is tested; keep it that way.
