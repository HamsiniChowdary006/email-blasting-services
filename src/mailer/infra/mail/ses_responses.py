from email import policy
from email.message import EmailMessage
from email.utils import formataddr

from mailer.domain.errors import Err, ErrorClass, Ok, Result, SendError
from mailer.domain.ports import OutgoingMessage
from mailer.domain.rendering import RenderedMessage
from mailer.domain.ses_setup import SesAccountSnapshot, SesIdentitySnapshot
from mailer.domain.values import ProviderMessageId
from mailer.infra.mail.ses_gateway_types import (
    SesAccountResponse,
    SesIdentityResponse,
    SesSendResponse,
)


def raw_mime(message: OutgoingMessage) -> bytes:
    mime = EmailMessage(policy=policy.SMTP)
    mime["From"] = formataddr((message.from_name, str(message.from_address)))
    mime["To"] = str(message.to)
    mime["Reply-To"] = str(message.reply_to)
    mime["Subject"] = message.subject
    if isinstance(message, RenderedMessage):
        for name, value in message.headers:
            mime[name] = value
    mime.set_content(message.text_body)
    if message.html_body is not None:
        mime.add_alternative(message.html_body, subtype="html")
    return mime.as_bytes()


def provider_result(
    response: SesSendResponse,
) -> Result[ProviderMessageId, SendError]:
    message_id = response.get("MessageId", "")
    if not message_id.strip():
        return Err(
            SendError(
                ErrorClass.TRANSIENT,
                "MissingProviderMessageId",
                "SES accepted the message without a provider message id.",
            )
        )
    return Ok(ProviderMessageId(message_id))


def identity_snapshot_from_response(
    identity: str, response: SesIdentityResponse
) -> SesIdentitySnapshot:
    raw_status = response.get("VerificationStatus", "NOT_STARTED")
    verified = raw_status == "SUCCESS" and response.get(
        "VerifiedForSendingStatus", False
    )
    dkim = response.get("DkimAttributes", {})
    return SesIdentitySnapshot(
        identity=identity,
        verified_for_sending=verified,
        verification_status=raw_status,
        dkim_status=dkim.get("Status", "NOT_STARTED"),
        dkim_tokens=tuple(dkim.get("Tokens", [])),
        dkim_hosted_zone=dkim.get("SigningHostedZone", ""),
    )


def account_snapshot_from_response(
    response: SesAccountResponse,
) -> SesAccountSnapshot:
    quota = response.get("SendQuota", {})
    return SesAccountSnapshot(
        production_access=response.get("ProductionAccessEnabled", False),
        sending_enabled=response.get("SendingEnabled", False),
        enforcement_status=response.get("EnforcementStatus", ""),
        max_24_hour_send=quota.get("Max24HourSend"),
        max_send_rate=quota.get("MaxSendRate"),
        sent_last_24_hours=quota.get("SentLast24Hours"),
    )
