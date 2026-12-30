# ADR-27: Encrypted backup file

Status: accepted 2026-12-30.

Secrets and local data stay on the user's computer; they are not stored on
the account service. Settings offers an encrypted backup file protected by a
user passphrase (Argon2id key derivation, AES-256-GCM authenticated
encryption, random salt and nonce per export). The file contains the SES
secret, settings, template, campaigns and recipient lists, suppressions and
SES wizard state. It does not contain login sessions, licence state or audit
history.

Restore requires signing in first, replaces the local data above in one
transaction, and pauses scheduled campaigns so nothing sends by surprise.
A wrong passphrase or tampered file fails without changing local data.
Losing the passphrase means the backup cannot be opened; there is no reset.
