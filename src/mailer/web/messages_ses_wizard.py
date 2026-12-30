from mailer.web.messages_ses_wizard_copy import STEP_COPY

WIZARD_HEADING = "Amazon SES setup"
WIZARD_INTRO = (
    "Set up your own Amazon SES account so this app can send from your "
    "domain. You can leave and come back: your place and your answers are "
    "saved on this computer, and each step is checked against SES itself "
    "wherever SES can answer."
)
WIZARD_LINK = "SES setup"
FAKE_MODE_BANNER = (
    "Test mode: this copy of the app is using a fake mail gateway, so the "
    "checks below are simulated and nothing is sent to Amazon SES."
)
SETTINGS_MISSING_BANNER = (
    "Save your business and sender details in Settings first. The wizard "
    "uses them for the DNS records, the production-access text and the "
    "test send."
)
CHECK_AGAIN = "Check again"
BACK_BUTTON = "Back"
CONTINUE_BUTTON = "Continue"
COPY_BUTTON = "Copy"
COPIED_TEXT = "Copied."
STATE_LABELS = {
    "done": "Done",
    "attention": "Needs attention",
    "todo": "Not started",
}
STEP_TITLES = {
    1: "Choose your region",
    2: "Verify your sending subdomain",
    3: "Verify your test inboxes",
    4: "Request production access",
    5: "Enter your IAM credentials",
    6: "Send the simulator test",
}
REGION_INTRO = (
    "SES identities, sandbox status and sending quotas are separate in "
    "every AWS region. Pick the region closest to your recipients, then "
    "do every step below in that same region in the AWS console. If you "
    "already created an identity in a region, choose that region here."
)
REGION_LABEL = "Amazon SES region"
REGION_SAVE = "Save region and continue"
SUBDOMAIN_INTRO = (
    "Sending from a dedicated subdomain keeps this mail's reputation "
    "apart from your normal mailbox. In the SES console, open Verified "
    "identities, choose Create identity, choose Domain, enter the "
    "subdomain below and enable Easy DKIM with a 2048-bit key. Then "
    "publish these DNS records exactly as shown."
)
SUBDOMAIN_LABEL = "Sending subdomain"
SUBDOMAIN_SAVE = "Save subdomain and continue"
DNS_HEADING = "DNS records to publish"
DNS_TYPE_COL = "Type"
DNS_HOST_COL = "Host"
DNS_VALUE_COL = "Value"
DNS_PURPOSE_COL = "Why"
DNS_PURPOSES = {
    "dkim": "DKIM signing (Easy DKIM)",
    "spf": "SPF: authorizes SES for this subdomain",
    "dmarc": "DMARC monitoring for your domain",
}
DKIM_PLACEHOLDER_NOTE = (
    "The three DKIM CNAMEs contain unique tokens that SES shows when you "
    "create the identity. Publish the exact records from the SES console. "
    "After you save credentials in step 5, this page reads the real "
    "tokens back from SES and shows them here."
)
SPF_NOTE = (
    "If that host already has an SPF record, merge include:amazonses.com "
    "into it instead of adding a second SPF record."
)
DMARC_NOTE = (
    "Start DMARC at p=none (monitoring). Make sure the dmarc@ mailbox or "
    "alias exists to receive reports, or edit the rua address to a "
    "mailbox you read. Tighten to p=quarantine, then p=reject, after "
    "2-4 weeks of clean reports."
)
INBOXES_INTRO = (
    "While SES is in the sandbox, it only sends to verified identities. "
    "In the SES console, open Verified identities, choose Create "
    "identity, choose Email address, and verify each address below. SES "
    "emails a confirmation link to that inbox; open it to finish. Your "
    "sign-in address must be verified so sign-in codes can reach you "
    "before production access is granted."
)
SIGN_IN_INBOX_LABEL = "Your sign-in email"
TEST_INBOX_LABEL = "A test inbox you control"
TEST_INBOX_HELP = (
    "Use a real inbox you can open, different from your sign-in email if "
    "you have one. The first real test message goes here."
)
INBOXES_SAVE = "Save test inbox and continue"
PRODUCTION_INTRO = (
    "New SES accounts start in the sandbox: verified recipients only, "
    "with low limits. In the SES console, open Account dashboard and "
    "choose Request production access. AWS reviews the request manually "
    "and can take up to 96 hours for a first response, so send it early. "
    "Copy the answers below into the form."
)
MAIL_TYPE_LABEL = "Mail type"
MAIL_TYPE_TEXT = "Marketing"
WEBSITE_LABEL = "Your public website URL"
USE_CASE_LABEL = "Use case description"
PRODUCTION_REQUESTED_LABEL = "I have sent the production-access request"
PRODUCTION_SAVE = "Save and continue"
PRODUCTION_LOCKED = (
    "This step unlocks once your account verification is complete. "
    "Sending stays off until then. You can finish the other steps "
    "meanwhile, and check verification again from the Account page."
)
QUOTA_HEADING = "What SES reports for your account"
CREDENTIALS_INTRO = (
    "Create a dedicated IAM user for this app with programmatic access "
    "and only the policy below: send from your subdomain, and read the "
    "setup status this wizard checks. Replace YOUR_AWS_ACCOUNT_ID with "
    "your AWS account ID. Never reuse personal AWS keys. The secret is "
    "stored on this computer only and is never shown again."
)
POLICY_LABEL = "Least-privilege IAM policy"
ACCESS_KEY_LABEL = "SES access key ID"
SECRET_LABEL = "SES secret access key"
SECRET_HELP = "Leave blank to keep the secret already saved."
CREDENTIALS_SAVE = "Save credentials and continue"
SIMULATOR_INTRO = (
    "Send one test message to each SES mailbox simulator address. The "
    "simulator proves sending works, including how a bounce and a spam "
    "complaint come back, without reaching a real inbox and without "
    "counting toward your sending quota or bounce and complaint rates. "
    "It also works while you are still in the sandbox."
)
SIMULATOR_KIND_LABELS = {
    "success": "Successful delivery",
    "bounce": "Bounce (address does not exist)",
    "complaint": "Spam complaint",
}
SIMULATOR_SEND = "Send the three simulator tests"
SIMULATOR_PASSED = (
    "Simulator test passed. SES accepted all three test messages. Keep "
    "the first real campaigns small and the warm-up ramp on."
)
SIMULATOR_FAILED_PREFIX = "The simulator test did not finish."
NOTICES = {
    "region_saved": "Region saved.",
    "subdomain_saved": "Sending subdomain saved.",
    "test_inbox_saved": "Test inbox saved.",
    "production_saved": "Production-access step saved.",
    "credentials_saved": "Credentials saved. The checks now run against SES.",
    "simulator_sent": "Simulator tests sent.",
}

FIELD_ERRORS = {
    ("ses_region", "required"): "Choose your Amazon SES region.",
    ("ses_region", "invalid_format"): "Choose a region like us-east-1.",
    ("sending_subdomain", "domain_mismatch"): (
        "Use your business domain or a subdomain of it that covers your "
        "from address, like send.example.com."
    ),
    ("test_inbox", "invalid_format"): (
        "Enter a real inbox you control. Simulator addresses are used in "
        "the last step, not here."
    ),
    ("website_url", "invalid_format"): (
        "Enter your public website address starting with https://"
    ),
    ("ses_access_key_id", "required"): "Paste the access key ID from IAM.",
    ("ses_access_key_id", "invalid_format"): (
        "Copy the access key ID exactly as AWS shows it."
    ),
    ("ses_secret", "required"): "Paste the secret access key from IAM.",
    ("ses_secret", "invalid_format"): (
        "Copy the secret access key exactly as AWS shows it."
    ),
    ("ses_secret", "too_long"): "That secret is too long to be an AWS secret key.",
    ("production", "required"): PRODUCTION_LOCKED,
    ("settings", "required"): (
        "Save your business and sender details in Settings first."
    ),
}


def step_copy(detail: str) -> tuple[str, str]:
    return STEP_COPY.get(
        detail,
        (
            "Check this step in the SES console.",
            "SES reported a state this wizard does not recognise. Open "
            "the SES console in the region from step 1, follow the "
            "status it shows, then choose Check again.",
        ),
    )


def field_error(field: str, kind: str) -> str:
    return FIELD_ERRORS.get((field, kind), "Check this field and try again.")


def notice_text(key: str) -> str:
    return NOTICES.get(key, "")


def quota_text(
    production: bool,
    max_24_hour_send: float | None,
    max_send_rate: float | None,
    sent_last_24_hours: float | None,
) -> str:
    mode = "Production access" if production else "Sandbox"
    parts = [mode]
    if max_24_hour_send is not None:
        parts.append(f"quota {int(max_24_hour_send):,} messages per 24 hours")
    if max_send_rate is not None:
        parts.append(f"at most {max_send_rate:g} messages per second")
    if sent_last_24_hours is not None:
        parts.append(f"{int(sent_last_24_hours):,} sent in the last 24 hours")
    return "; ".join(parts) + "."
