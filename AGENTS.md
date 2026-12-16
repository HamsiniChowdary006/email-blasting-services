# AGENTS.md

Rules for any AI coding agent working in this repository. You have no memory of earlier sessions and other agents (Claude Code, Codex, Copilot, Antigravity) also work here. The repository is the memory. Read this file first, then the docs it points to.

## What this is

Claims Mailer: a standard desktop product (Windows .exe, downloadable only from our domain) that lets verified businesses send up to 500 individual emails a day through their own AWS SES, paced across the day, with compliance built in (ADR-13). Correctness and verification matter more than speed or features. The earlier single-client hosted model is superseded; see PRD v3.

Read before coding: `docs/PRD.md`, `docs/ARCHITECTURE.md`, `docs/UI_UX.md`. They are authoritative. If code and docs disagree, stop and report it; do not pick silently.

## Commands

- `make check` runs everything: format check, ruff, mypy strict, import-linter, custom checks, guardrail canaries, unit and property tests. It must pass with zero warnings before you say a task is done.
- `make test-e2e` runs end-to-end scenarios through the verification driver and saves screenshots to `artifacts/`.
- `make mutate` runs mutation testing on the critical modules.
- `make run` starts the app locally with a fake mail gateway and a fake clock.

## Layout and the rule behind it

`domain` (pure decisions) -> `application` (use cases) -> `web` and `infra` (I/O). Dependencies point inward only; `bootstrap.py` wires everything. If your code touches the network, disk, clock or randomness it belongs in `infra` behind a port in `domain/ports.py`. Import-linter fails the build otherwise. See `docs/ARCHITECTURE.md` section 4.

## Hard rules (each is machine-checked; the checker tells you the fix)

1. **No comments.** Only `type: ignore[code]`, `noqa: CODE`, `pragma: no cover` are allowed. Put meaning into names, types, tests, or an ADR in `docs/ADR/`. Do not add docstrings that restate the code; one short line at most on public domain functions.
2. **Only `application/sending.py` calls the mail gateway; only `infra/mail/ses_gateway.py` calls SES.** Never add another send path.
3. **Never read the system clock, call `random`, or sleep** in `domain` or `application`. Use the `Clock`, `Rng`, `SecretSource` ports.
4. **SQL is parameterized and literal.** No f-strings or concatenation in SQL.
5. **No `Any`, no bare `except`, no `except Exception`** outside the two allow-listed boundaries.
6. **No `print`, `eval`, `exec`, `pickle`, `subprocess`, `|safe` in templates.**
7. **No new dependencies** without an ADR and an `ALLOWED_DEPS.txt` change.
8. **No TODO, FIXME, dead code, commented-out code, or workaround shims.** If something is not finished, do not merge it.
9. **Files under 400 lines, functions under complexity 10 and 5 parameters.** Split instead of suppressing.
10. **Do not weaken a check, lint rule, type setting, or test to make something pass.** If a rule is wrong, stop and explain why; a human decides.

## Invariants that must never break

- No email is sent twice.
- A suppressed address is never emailed.
- Never more than the daily cap per day.
- Every outgoing marketing message contains the unsubscribe link, the one-click headers and the postal address.
- After a crash, uncertain sends become "needs review", never an automatic resend.
- After downtime, remaining sends are re-planned, never sent in a burst.

Changing code near an invariant requires a test that would fail if the invariant broke.

## Coding principles (Lauren Tan, @poteto — adopted 2026-12-16)

- **Inverse trust pyramid.** Put the strongest constraints in the codebase and API
  design itself, so wrong actions cannot be written. Next layer: deterministic
  checks, lint, types and tests. Next: runtime and formal verification. Prose rules
  are the last and weakest layer; this file is prose, so anything that matters must
  also exist in a stronger layer.
- **Every correction becomes a deterministic check, or is eliminated by
  architecture.** When a defect or review finding appears, first restructure so it
  cannot recur; else add a check in `tools/checks/` plus a guardrail canary; then
  remove other occurrences; then a regression test. Never fix with a comment or a
  promise to be careful (comments are banned above for the same reason).
- **Verification over generation.** Every slice ships with runnable proof, not just
  code: tests, driver scenarios, screenshots or a smoke build, named in the PR.
  Passing unit tests alone is not evidence a user-visible flow works.
- **Codebase as garden.** Agents and humans copy what they see. No copied
  anti-patterns, no shortcut justified in prose, one pattern per problem, delete
  code you replace. Leave each area cleaner than you found it.
- **Small reviewable PRs.** One slice per PR, opened continuously in dependency
  order, each with its verification artifact attached. The owner reviews and
  merges; agents never merge their own PRs.

## How to work

1. Restate the task and list the files you expect to touch. Keep the diff small and focused on one task.
2. Write or update the failing test first when behavior changes.
3. Implement the smallest change that satisfies the spec.
4. Run `make check`. Fix the root cause of every failure; do not silence.
5. For anything user-visible, run the app and drive it with `tools/driver` for the relevant feature IDs (see the feature map in `docs/PRD.md`), and read the screenshots. Passing unit tests is not evidence that the screen works.
6. Report: what changed, which feature IDs you exercised, where the evidence is, anything you could not verify. Never claim something works that you did not run.

## When you repeat a mistake or find a defect

Do not write advice in this file. In this order: (1) change the structure or add a type so the mistake cannot be written; (2) if that is not possible, add a check in `tools/checks/` whose message states what to do instead, and a canary test in `tests/guardrails/`; (3) remove other occurrences of the bad pattern from the repo so nobody copies it; (4) add a regression test. Prose is the last resort.

## Keep the repo a good example

Agents copy what they see. Follow the existing pattern for each kind of thing (repository, use case, route, test). If you find two patterns for the same problem, unify them in a separate, small commit. Delete code you replace.

## Testing expectations

- Domain code: unit tests plus property tests with hypothesis for anything with invariants (scheduler, parsing, state machine). Branch coverage on `domain` at least 95 percent.
- Use the fake gateway and fake clock for application and end-to-end tests. Tests never touch real SES. Contract tests against SES simulator addresses are marked `manual` and are run by a human with credentials.
- Test names describe behavior ("suppressed_address_is_skipped_at_send_time").

## Security and privacy

No secrets in the repo, logs or diagnostics. Mask emails in logs. Treat all uploaded files and webhook bodies as hostile. Every state-changing route needs CSRF protection and authentication unless it is the public unsubscribe POST or the signed SNS webhook.

## Stop and ask when

- A requirement is ambiguous or contradicts another document.
- You need a new dependency, a schema change that rewrites data, or to touch the invariants.
- A check fails and the only way to pass seems to be weakening it.
- You cannot verify a user-visible change by running it.

Leave a short note in your report instead of guessing.

## Commit style

One task per commit. Message: imperative summary, then a line listing feature IDs and checks run. Never commit with failing checks.
