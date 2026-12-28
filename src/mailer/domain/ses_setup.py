import json
from dataclasses import dataclass
from datetime import datetime
from enum import Enum

from mailer.domain.errors import Result, SendError
from mailer.domain.user_config import UserConfig, valid_domain_name

SES_REGIONS = (
    "us-east-1",
    "us-east-2",
    "us-west-1",
    "us-west-2",
    "ca-central-1",
    "sa-east-1",
    "eu-west-1",
    "eu-west-2",
    "eu-west-3",
    "eu-central-1",
    "eu-north-1",
    "ap-south-1",
    "ap-southeast-1",
    "ap-southeast-2",
    "ap-northeast-1",
    "ap-northeast-2",
    "af-south-1",
    "me-central-1",
    "il-central-1",
)
WORKING_DAYS_PER_MONTH = 22
REGISTRABLE_DOMAIN_LABELS = 2
SIMULATOR_DOMAIN = "simulator.amazonses.com"
CREDENTIAL_ERROR_CODES = frozenset(
    {
        "AccessDenied",
        "AccessDeniedException",
        "AuthFailure",
        "ExpiredToken",
        "ExpiredTokenException",
        "InvalidAccessKeyId",
        "InvalidClientTokenId",
        "NoCredentialsError",
        "PartialCredentialsError",
        "SignatureDoesNotMatch",
        "TokenRefreshRequired",
        "UnauthorizedOperation",
    }
)
NOT_FOUND_CODES = frozenset({"NotFoundException", "NoSuchEntity"})


class WizardStep(Enum):
    REGION = 1
    SUBDOMAIN = 2
    TEST_INBOXES = 3
    PRODUCTION = 4
    CREDENTIALS = 5
    SIMULATOR = 6


class StepState(Enum):
    DONE = "done"
    ATTENTION = "attention"
    NOT_STARTED = "todo"


class SimulatorKind(Enum):
    SUCCESS = "success"
    BOUNCE = "bounce"
    COMPLAINT = "complaint"

    @property
    def address(self) -> str:
        return f"{self.value}@{SIMULATOR_DOMAIN}"


@dataclass(frozen=True)
class SesIdentitySnapshot:
    identity: str
    verified_for_sending: bool
    verification_status: str
    dkim_status: str
    dkim_tokens: tuple[str, ...] = ()
    dkim_hosted_zone: str = ""
    is_fake: bool = False


@dataclass(frozen=True)
class SesAccountSnapshot:
    production_access: bool
    sending_enabled: bool
    enforcement_status: str
    max_24_hour_send: float | None = None
    max_send_rate: float | None = None
    sent_last_24_hours: float | None = None
    is_fake: bool = False


@dataclass(frozen=True)
class SesWizardState:
    current_step: int = 1
    region: str = ""
    sending_subdomain: str = ""
    test_inbox: str = ""
    website_url: str = ""
    production_requested_at: datetime | None = None
    simulator_success_at: datetime | None = None
    simulator_bounce_at: datetime | None = None
    simulator_complaint_at: datetime | None = None
    simulator_error_code: str = ""


@dataclass(frozen=True)
class LiveChecks:
    subdomain: Result[SesIdentitySnapshot, SendError] | None = None
    sign_in: Result[SesIdentitySnapshot, SendError] | None = None
    test_inbox: Result[SesIdentitySnapshot, SendError] | None = None
    account: Result[SesAccountSnapshot, SendError] | None = None


@dataclass(frozen=True)
class StepAssessment:
    step: WizardStep
    state: StepState
    detail: str


@dataclass(frozen=True)
class DnsRecord:
    kind: str
    host: str
    value: str
    purpose: str
    is_placeholder: bool = False


def monthly_volume(daily_cap: int) -> int:
    return daily_cap * WORKING_DAYS_PER_MONTH


def effective_region(state: SesWizardState, config: UserConfig | None) -> str:
    if config is not None:
        return config.ses_region.value
    return state.region


def effective_subdomain(state: SesWizardState, config: UserConfig | None) -> str:
    if state.sending_subdomain:
        return state.sending_subdomain
    if config is not None:
        return config.from_address.value.partition("@")[2]
    return ""


def valid_sending_subdomain(value: str, config: UserConfig | None) -> bool:
    candidate = value.strip().lower()
    if not valid_domain_name(candidate):
        return False
    if config is None:
        return True
    from_domain = config.from_address.value.partition("@")[2]
    covers_from = from_domain == candidate or from_domain.endswith("." + candidate)
    within_business = candidate == config.business_domain.value or candidate.endswith(
        "." + config.business_domain.value
    )
    return covers_from and within_business


def dmarc_domain(subdomain: str, business_domain: str) -> str:
    if business_domain != subdomain:
        return business_domain
    labels = subdomain.split(".")
    if len(labels) > REGISTRABLE_DOMAIN_LABELS:
        return ".".join(labels[1:])
    return business_domain


def dns_records(
    subdomain: str,
    business_domain: str,
    snapshot: SesIdentitySnapshot | None,
) -> tuple[DnsRecord, ...]:
    return (
        *dkim_records(subdomain, snapshot),
        DnsRecord(
            "TXT",
            subdomain,
            "v=spf1 include:amazonses.com ~all",
            "spf",
        ),
        DnsRecord(
            "TXT",
            f"_dmarc.{business_domain}",
            f"v=DMARC1; p=none; rua=mailto:dmarc@{business_domain}; fo=1",
            "dmarc",
        ),
    )


def dkim_records(
    subdomain: str, snapshot: SesIdentitySnapshot | None
) -> tuple[DnsRecord, ...]:
    if snapshot is None or not snapshot.dkim_tokens:
        return (
            DnsRecord(
                "CNAME",
                f"<token>._domainkey.{subdomain}",
                "<token>.dkim.amazonses.com",
                "dkim",
                True,
            ),
        )
    zone = snapshot.dkim_hosted_zone or "dkim.amazonses.com"
    return tuple(
        DnsRecord(
            "CNAME",
            f"{token}._domainkey.{subdomain}",
            f"{token}.{zone}",
            "dkim",
        )
        for token in snapshot.dkim_tokens
    )


def production_use_case_text(config: UserConfig) -> str:
    cap = config.daily_cap.value
    monthly = monthly_volume(cap)
    return (
        f"We send individualized business outreach email for "
        f"{config.business_name} ({config.business_domain.value}) to our own "
        f"prospect and customer list, at most {cap} messages per day "
        f"(about {monthly:,} messages per month), paced across business "
        "hours. Every message is sent individually (no CC/BCC lists) from "
        f"{config.from_address.value} and contains a one-click unsubscribe "
        "link and our postal address. Addresses that unsubscribe, "
        "hard-bounce, or complain are added to a permanent suppression list "
        "and are never emailed again; suppression is checked both when a "
        "list is uploaded and again at send time. We monitor bounce and "
        "complaint rates after every campaign and pause sending if the "
        "bounce rate reaches 5% or the complaint rate reaches 0.1%. A new "
        "sending domain starts with a warm-up ramp below the daily cap. "
        "Recipients who did not opt in are business contacts; every message "
        "identifies our company and offers immediate opt-out."
    )


def iam_policy_text(
    region: str, subdomain: str, inbox_identities: tuple[str, ...]
) -> str:
    base = f"arn:aws:ses:{region}:YOUR_AWS_ACCOUNT_ID"
    read_resources = [f"{base}:identity/*", f"{base}:identity/{subdomain}"]
    read_resources.extend(
        f"{base}:identity/{identity}" for identity in inbox_identities
    )
    policy = {
        "Version": "2012-10-17",
        "Statement": [
            {
                "Sid": "SendFromIdentity",
                "Effect": "Allow",
                "Action": ["ses:SendEmail", "ses:SendRawEmail"],
                "Resource": [
                    f"{base}:identity/*",
                    f"{base}:configuration-set/*",
                ],
            },
            {
                "Sid": "ReadSetupStatus",
                "Effect": "Allow",
                "Action": ["ses:GetEmailIdentity"],
                "Resource": read_resources,
            },
            {
                "Sid": "ReadAccountStatus",
                "Effect": "Allow",
                "Action": ["ses:GetAccount"],
                "Resource": ["*"],
            },
        ],
    }
    return json.dumps(policy, indent=2)
