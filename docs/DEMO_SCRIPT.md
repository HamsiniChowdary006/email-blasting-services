# Client demo dry-run script (5–10 minutes)

Plain-English click path for showing the dashboard overview with the
local demo data. Everything on screen is fictional demo data
(example.com contacts); say so up front. Nothing sends for real during
the demo.

## Before the call (not shown to the client)

1. Terminal 1: account service running with the dev OTP provider.
2. Seed both demo layers once (safe to re-run):
   `python -m service.seed_demo` then `python -m mailer.seed_demo`
   with `SERVICE_ALLOW_DEMO_SEED=true` and
   `CLAIMS_MAILER_GATEWAY=fake` set.
3. Terminal 2: desktop app running; log in as
   `demo@demo.example.com` with the code from terminal 1, and leave the
   dashboard open.
4. Keep terminals, code, the repository and any tokens off the shared
   screen. Share only the app window.

## The tour

1. **Dashboard (1 minute).** "This is the home screen. Today's campaign
   is part-way through its day: 40 emails sent so far, more scheduled
   later today, and the daily limit is 300, so sending is paced rather
   than blasted." Point at today's progress, the scheduled count and
   recent activity.
2. **Campaigns (2 minutes).** Show the completed welcome series and
   monthly newsletter with their sent, bounced and unsubscribed
   numbers. "Every campaign keeps its full history, so you can see
   exactly what went out and what came back." Show the paused example:
   "If bounce or complaint rates ever look unhealthy, sending pauses
   itself and waits for a person to review and resume — it never keeps
   pushing into a problem."
3. **Templates (1 minute).** Open the template and show the
   personalisation placeholder. "Each email is individual, addressed
   to the person by name, from your own verified domain."
4. **Contact lists (1 minute).** Show the draft campaign's list and
   segments. "Lists come in from a spreadsheet; duplicates and invalid
   addresses are tidied before anything is sent."
5. **Review and schedule (2 minutes).** Open the draft, walk the review
   step — who gets it, what it says, when it goes — and schedule it.
   "Nothing goes out until you have seen this screen and confirmed."
   In the demo this records locally only; no real email leaves.
6. **Compliance (1 minute).** Open the suppression list. "Anyone who
   unsubscribes, bounces or complains is never emailed again — the
   system checks again at the moment of sending. Every marketing email
   carries an unsubscribe link and your postal address automatically."
7. **Verification and safety (1 minute).** Explain, without showing
   admin screens: "Accounts are verified before sending unlocks, so
   scammers cannot use the product, and nobody can send pretending to
   be a government body, a bank or another company. If an account is
   ever suspended, sending stops within 24 to 48 hours."

## What not to show

- Code, the repository, terminals, environment variables, tokens or
  keys, the owner admin panel, or this script.
- Do not promise a launch date beyond what has already been agreed.

## If something errors

- Stay calm and narrate: "That is the demo data refreshing; give me a
  moment." Reload the page once.
- If login expired, request a fresh code and read it from terminal 1
  off-screen.
- If the app will not recover, switch to talking through the completed
  campaign numbers from memory of the tour above and offer a follow-up
  session. Do not debug on the call.

## Resetting for a fresh demo

Stop both terminals. Delete the desktop app-data folder used for the
demo (`%TEMP%\claims-mailer-test` if you used the README override) and
the local service database file (`data\service.db`), then repeat the
seed steps above. The seed is idempotent, so re-running it without
deleting also restores the same demo state.
