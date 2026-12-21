SANDBOX_TEST_BANNER = (
    "Sandbox test mode: your mail provider account is still in the "
    "sandbox, so this is a test send to verified addresses only. Real "
    "campaigns need production access."
)

SANDBOX_BLOCK_TEXTS = {
    "sandbox_unverified": (
        "Sandbox test mode only sends to verified addresses. Verify every "
        "recipient in SES first, or wait for production access."
    ),
    "sandbox_too_many": (
        "Sandbox test mode is limited to 10 recipients. Use a smaller "
        "test list, or wait for production access for real campaigns."
    ),
    "sending_disabled": "Sending is turned off for this mail provider account.",
    "account_unknown": (
        "The mail provider account could not be checked, so sending "
        "stays locked. Check the credentials and connection."
    ),
}


def sandbox_block_text(reason: str) -> str:
    return SANDBOX_BLOCK_TEXTS.get(reason, SANDBOX_BLOCK_TEXTS["account_unknown"])
