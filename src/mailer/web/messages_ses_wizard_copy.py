STEP_COPY = {
    "region_saved": (
        "Region chosen.",
        "Make sure the SES console region matches this choice for every step below.",
    ),
    "region_missing": (
        "Choose a region to start.",
        "Pick the SES region closest to your recipients, then use that "
        "same region in the AWS console.",
    ),
    "subdomain_missing": (
        "Choose your sending subdomain.",
        "Use a dedicated subdomain of your business domain, for example "
        "send.yourdomain.com, and make your from address use it.",
    ),
    "awaiting_credentials": (
        "This step is checked live once credentials are saved.",
        "Do the console steps now, then save credentials in step 5. "
        "This page will then ask SES directly whether it worked.",
    ),
    "identity_not_found": (
        "SES could not find this identity in the chosen region.",
        "In the SES console for this region, open Verified identities, "
        "choose Create identity, choose Domain, and enter the subdomain "
        "exactly as shown. Check the region matches step 1.",
    ),
    "credentials_rejected": (
        "SES rejected the saved credentials.",
        "Check the access key and secret belong to the IAM user with the "
        "policy in step 5, in this account and region. Create a fresh "
        "access key if you are unsure, then save it here.",
    ),
    "check_unavailable": (
        "SES could not be checked just now.",
        "This is usually a network or throttling problem. Wait a moment "
        "and choose Check again. Nothing you saved is lost.",
    ),
    "identity_pending": (
        "SES is still verifying the subdomain.",
        "Publish all three DKIM CNAME records exactly as shown and wait. "
        "Verification usually completes within an hour; DNS can take up "
        "to 72 hours. Then choose Check again.",
    ),
    "identity_failed": (
        "SES could not verify the subdomain.",
        "Compare each DKIM CNAME in your DNS with the records shown "
        "here and in the SES console, character for character. Fix any "
        "mismatch, remove duplicate records, then wait and check again.",
    ),
    "identity_temporary_failure": (
        "SES hit a temporary problem verifying the subdomain.",
        "Wait a few minutes and choose Check again. If it keeps "
        "happening, re-check the DKIM CNAME records in your DNS.",
    ),
    "identity_not_started": (
        "Verification has not started for this subdomain.",
        "Create the domain identity in the SES console with Easy DKIM "
        "enabled, then publish the three CNAME records SES shows.",
    ),
    "identity_unverified": (
        "The subdomain is not verified for sending yet.",
        "Open the identity in the SES console and follow its status. "
        "Publish the DKIM CNAME records exactly as shown, then check "
        "again.",
    ),
    "dkim_pending": (
        "The subdomain is verified, but DKIM is still pending.",
        "Publish all three DKIM CNAME records exactly as shown. DKIM "
        "usually turns on within an hour of the records going live.",
    ),
    "dkim_failed": (
        "DKIM setup failed for this subdomain.",
        "Compare the three DKIM CNAME records in your DNS with the "
        "records shown here. Fix any mismatch or duplicate, then wait "
        "and check again. Mail without DKIM is much more likely to be "
        "treated as spam.",
    ),
    "dkim_temporary_failure": (
        "SES hit a temporary problem checking DKIM.",
        "Wait a few minutes and choose Check again.",
    ),
    "dkim_not_started": (
        "DKIM is not set up for this subdomain.",
        "Open the identity in the SES console, enable Easy DKIM, and "
        "publish the three CNAME records SES shows.",
    ),
    "subdomain_verified": (
        "Subdomain verified and DKIM is on.",
        "Keep the DNS records in place. Removing them stops sending.",
    ),
    "test_inbox_missing": (
        "Add a test inbox you control.",
        "While you are in the sandbox, SES only sends to verified "
        "identities, so verify your sign-in email and one test inbox.",
    ),
    "inbox_not_verified": (
        "One of these inboxes is not verified in SES.",
        "In the SES console, create an email identity for each address "
        "below and open the confirmation link SES emails to that inbox. "
        "Check you are in the region from step 1.",
    ),
    "inbox_pending": (
        "An inbox verification is still pending.",
        "Open the confirmation link SES emailed to that inbox. The "
        "link expires, so create the identity again if it is old.",
    ),
    "inbox_failed": (
        "An inbox verification failed.",
        "Create the email identity again in the SES console and open "
        "the new confirmation link from that inbox.",
    ),
    "inboxes_verified": (
        "Both inboxes are verified.",
        "Sign-in codes and sandbox test mail can reach them now.",
    ),
    "production_inboxes": (
        "Production access is granted, so inbox verification is no longer required.",
        "SES can now send to unverified recipients. Keeping a verified "
        "test inbox is still useful for your first real test.",
    ),
    "requested_awaiting_credentials": (
        "Request noted. It is checked live once credentials are saved.",
        "AWS can take up to 96 hours for a first response. Save "
        "credentials in step 5 and this page will show the sandbox "
        "status SES reports.",
    ),
    "sandbox_not_requested": (
        "Your account is still in the SES sandbox.",
        "Request production access in the SES console Account "
        "dashboard, using the answers below. Until AWS grants it, you "
        "can only send to verified identities and the simulator.",
    ),
    "sandbox_requested": (
        "Your account is still in the SES sandbox.",
        "Your request is noted here. AWS can take up to 96 hours for a "
        "first response and may email you questions; answer them, then "
        "choose Check again.",
    ),
    "sending_disabled": (
        "SES has sending disabled for this account.",
        "Open the SES console Account dashboard and read the "
        "enforcement notice. Fix the cause it names, usually bounce or "
        "complaint rates, before sending anything else.",
    ),
    "quota_below_cap": (
        "Your SES quota is below your daily sending limit.",
        "SES allows fewer messages per 24 hours than your configured "
        "daily cap. Lower the cap in Settings to fit the quota, or ask "
        "AWS for a quota increase after some clean sending history.",
    ),
    "production": (
        "Production access is granted and sending is enabled.",
        "Your SES quota covers your daily cap. Keep early campaigns "
        "small while the domain warms up.",
    ),
    "settings_missing": (
        "Save your sender details first.",
        "Open Settings, save your business, sender and limit details, "
        "then come back here to enter credentials.",
    ),
    "credentials_missing": (
        "No IAM credentials saved yet.",
        "Create the dedicated IAM user with the policy below, then "
        "paste its access key ID and secret here.",
    ),
    "secret_missing": (
        "An access key is saved without its secret.",
        "Paste the secret access key that belongs with the saved access "
        "key ID, or create a fresh access key in IAM and save both "
        "parts here.",
    ),
    "credentials_saved": (
        "Credentials saved and SES accepts them.",
        "The wizard checks identity, DKIM, sandbox status and quota "
        "with these credentials. Rotate them in IAM if they ever leak.",
    ),
    "simulator_not_run": (
        "The simulator test has not run yet.",
        "Send the three simulator tests once your subdomain is "
        "verified. It works in the sandbox and does not affect your "
        "quota or reputation.",
    ),
    "simulator_partial": (
        "Some simulator tests passed and some are still missing.",
        "Send the tests again. Ones that already passed are not resent.",
    ),
    "simulator_failed": (
        "The simulator test failed.",
        "Read the error below, fix that step, then send the tests "
        "again. Common causes are an unverified subdomain, the wrong "
        "region, or credentials without the policy in step 5.",
    ),
    "simulator_passed": (
        "Simulator test passed.",
        "SES accepted all three test messages. You are ready for a "
        "tiny first campaign to your verified test inbox.",
    ),
}
