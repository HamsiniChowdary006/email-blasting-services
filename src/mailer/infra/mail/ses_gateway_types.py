from typing import TypedDict


class SesRawContent(TypedDict):
    Data: bytes


class SesContent(TypedDict):
    Raw: SesRawContent


class SesDestination(TypedDict):
    ToAddresses: list[str]


class SesSendResponse(TypedDict, total=False):
    MessageId: str


class SesDkimAttributes(TypedDict, total=False):
    Status: str
    SigningEnabled: bool
    Tokens: list[str]
    SigningHostedZone: str


class SesIdentityResponse(TypedDict, total=False):
    VerificationStatus: str
    VerifiedForSendingStatus: bool
    DkimAttributes: SesDkimAttributes


class SesSendQuota(TypedDict, total=False):
    Max24HourSend: float
    MaxSendRate: float
    SentLast24Hours: float


class SesAccountResponse(TypedDict, total=False):
    ProductionAccessEnabled: bool
    SendingEnabled: bool
    EnforcementStatus: str
    SendQuota: SesSendQuota
