SETTINGS_FIELD_LABELS = {
    "business_name": "Business name",
    "business_domain": "Business domain",
    "from_name": "From name",
    "from_address": "From address",
    "reply_to_address": "Reply-to address",
    "postal_address": "Postal address",
    "daily_cap": "Daily sending limit",
    "ses_region": "Amazon SES region",
    "ses_access_key_id": "SES access key ID",
    "ses_secret": "SES secret access key",
}

SETTINGS_ERROR_TEXTS = {
    ("business_name", "required"): "Enter your business name.",
    ("business_name", "too_long"): "Keep the business name under 120 characters.",
    ("from_name", "required"): "Enter the name recipients will see.",
    ("from_name", "too_long"): "Keep the from name under 120 characters.",
    ("from_name", "invalid_format"): "Remove <, > and quote marks from the from name.",
    ("business_domain", "required"): "Enter your business domain, like example.com.",
    ("business_domain", "invalid_format"): (
        "Enter a domain like example.com, without https:// or a path."
    ),
    ("from_address", "required"): "Enter the address your emails come from.",
    ("from_address", "invalid_format"): "Enter a valid email address.",
    ("from_address", "domain_mismatch"): (
        "Use an address on your business domain or one of its subdomains, "
        "so recipients can tell the mail is really from you."
    ),
    ("reply_to_address", "required"): "Enter where replies should go.",
    ("reply_to_address", "invalid_format"): "Enter a valid email address.",
    ("business_name", "impersonation_blocked"): (
        "This name matches a protected organisation. Use your own business name."
    ),
    ("from_name", "impersonation_blocked"): (
        "This name matches a protected organisation. Use your own business name."
    ),
    ("from_address", "impersonation_blocked"): (
        "This address matches a protected organisation. Use your own address."
    ),
    ("reply_to_address", "impersonation_blocked"): (
        "This address matches a protected organisation. Use your own address."
    ),
    ("postal_address", "required"): (
        "Enter the postal address printed in every email. The law requires it."
    ),
    ("postal_address", "too_long"): "Keep the postal address under 500 characters.",
    ("daily_cap", "required"): "Enter how many emails may go out per day.",
    ("daily_cap", "invalid_format"): "Enter a whole number, like 250.",
    ("daily_cap", "out_of_range"): "Use a limit between 1 and 300 emails per day.",
    ("ses_region", "required"): "Enter your Amazon SES region, like us-east-1.",
    ("ses_region", "invalid_format"): "Enter a region like us-east-1 or ap-south-1.",
    ("ses_access_key_id", "required"): (
        "Enter the access key ID that belongs with the secret."
    ),
    ("ses_access_key_id", "invalid_format"): (
        "Copy the access key ID exactly as AWS shows it."
    ),
    ("ses_secret", "invalid_format"): (
        "Copy the secret access key exactly as AWS shows it, or tick remove "
        "instead of entering a new one."
    ),
    ("ses_secret", "too_long"): "That secret is too long to be an AWS secret key.",
}


def settings_field_error(field: str, kind: str) -> str:
    text = SETTINGS_ERROR_TEXTS.get((field, kind))
    if text is not None:
        return text
    label = SETTINGS_FIELD_LABELS.get(field, "This field")
    return f"Check {label.lower()} and try again."


BACKUP_HEADING = "Encrypted backup"
BACKUP_INTRO = (
    "Save one locked file with your SES secret, settings, template, lists "
    "and suppression list. Restore it after signing in on a new computer. "
    "Keep the passphrase safe: without it the file cannot be opened."
)
BACKUP_PASSPHRASE_LABEL = "Backup passphrase (at least 12 characters)"
BACKUP_CONFIRM_LABEL = "Repeat passphrase"
BACKUP_EXPORT_BUTTON = "Download encrypted backup"
BACKUP_RESTORE_HEADING = "Restore backup"
BACKUP_FILE_LABEL = "Choose backup file"
BACKUP_RESTORE_BUTTON = "Restore encrypted backup"
BACKUP_RESTORE_WARNING = (
    "Restore replaces current settings, template, lists and suppressions. "
    "Scheduled campaigns are paused so nothing sends by surprise."
)
BACKUP_ERROR = "That backup could not be opened. Check the file and passphrase."
BACKUP_PASSPHRASE_MISMATCH = "Passphrases do not match, or are under 12 characters."
