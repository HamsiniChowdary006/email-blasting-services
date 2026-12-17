from dataclasses import dataclass

from botocore.exceptions import ClientError  # type: ignore[import-untyped]

from mailer.infra.mail.ses_gateway_types import (
    SesAccountResponse,
    SesContent,
    SesDestination,
    SesIdentityResponse,
    SesSendResponse,
)


@dataclass(frozen=True)
class RecordedSend:
    from_address: str
    destination: SesDestination
    raw: bytes
    configuration_set: str | None


class StubSesClient:
    def __init__(self) -> None:
        self.sent: list[RecordedSend] = []
        self.identity_requests: list[str] = []
        self.send_result: SesSendResponse = {"MessageId": "ses-message-1"}
        self.identity_result: SesIdentityResponse = {
            "VerificationStatus": "SUCCESS",
            "VerifiedForSendingStatus": True,
            "DkimAttributes": {"Status": "SUCCESS", "SigningEnabled": True},
        }
        self.account_result: SesAccountResponse = {
            "ProductionAccessEnabled": True,
            "SendingEnabled": True,
            "EnforcementStatus": "HEALTHY",
        }
        self.account_requests = 0
        self.error: Exception | None = None

    def send_email(
        self,
        *,
        FromEmailAddress: str,
        Destination: SesDestination,
        Content: SesContent,
        ConfigurationSetName: str | None = None,
    ) -> SesSendResponse:
        self.sent.append(
            RecordedSend(
                FromEmailAddress,
                Destination,
                Content["Raw"]["Data"],
                ConfigurationSetName,
            )
        )
        if self.error is not None:
            raise self.error
        return self.send_result

    def get_email_identity(self, *, EmailIdentity: str) -> SesIdentityResponse:
        self.identity_requests.append(EmailIdentity)
        if self.error is not None:
            raise self.error
        return self.identity_result

    def get_account(self) -> SesAccountResponse:
        self.account_requests += 1
        if self.error is not None:
            raise self.error
        return self.account_result


def client_error(code: str, status: int, message: str) -> ClientError:
    return ClientError(
        {
            "Error": {"Code": code, "Message": message},
            "ResponseMetadata": {"HTTPStatusCode": status},
        },
        "SendEmail",
    )
