# ADR-14

Decision: Anti-impersonation screening (desktop pivot slice D7) is a pure domain
module (`domain/screening.py`) over a maintained data file
(`domain/protected_organizations.py`: government bodies, banks and major brands
with their aliases and official domains, seeded with Indian context). It screens
the sender display name, the sender address local part, the template subject and
the template body at template save and again at campaign queue time. A blocked
attempt is not saved or queued, explains itself in plain language, and writes an
`impersonation_blocked` audit event flagging the account. The sender address must
belong to the account's verified sending domain (SES also enforces this; the app
pre-checks so the failure is explainable before queueing).

Rules encoded in tests: display name and sender local part are strict (any
protected name blocks, including generic words such as Amazon or Apple, because a
sender name is an identity claim); the subject is strict for distinctive names
and contextual for generic aliases (Amazon the rainforest and apple pie pass,
"Amazon account alert" blocks); the body is contextual for every name (a mention
blocks only near credential/action language such as verify, OTP, suspended or
support, so discussing a brand in prose passes). An organization is exempt only
when the verified sending domain is that organization's domain or a subdomain of
it; lookalike domains never exempt. Normalization defeats trivial evasion: case,
spacing and punctuation splits, spaced letters, accents, zero-width characters,
common homoglyphs, leet substitutions (including the 1/i/l ambiguity), repeated
letters, and filler words such as official/support/alerts around a brand.

Reason: The pivot makes this a service anybody can use, so impersonation of
government bodies, banks and brands must be blocked by construction, not by
review. Screening is defence in depth alongside automated account verification
and SES domain ownership; it is not a complete anti-phishing system and the
blocklist will need additions over time, which is why it is a data file with a
seed-coverage test. False positives are resolved by the domain-match exemption
for the real organization and by rewording for everyone else; the audit event
gives support the evidence to review a disputed block. Until slice D2 lands
per-user config, bootstrap derives the screening identity from the existing
settings (company name as display name, sender address, its domain as the
verified domain); D2 replaces that derivation with the account's verified domain
without changing the domain interface (`ScreeningIdentity`). Screening runs on
the template text, not on per-recipient placeholder substitution, so a
recipient company value cannot be screened here; that residual risk is
accepted for D7 and can be revisited with send-time screening if abuse data
warrants it.
