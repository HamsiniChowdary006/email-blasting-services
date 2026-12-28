import base64
import json
from dataclasses import replace
from datetime import timedelta

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from mailer.domain.account import (
    AccountGrant,
    AccountProfile,
    AccountServiceError,
    AccountServiceErrorKind,
    AccountStatus,
    DocumentUpload,
    DomainProof,
    IdentityCheckLaunch,
    LicenseGrant,
    SignupDetails,
    VerificationOutcome,
    VerificationProgress,
)
from mailer.domain.errors import Err, Ok, Result
from tests.fakes.system import FakeClock

ACCOUNT_TOKEN = "faketoken"
PROOF = DomainProof("_claims-mailer.acme.test", "claims-mailer-verify=proof-value")


def encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def sample_profile(
    status: AccountStatus = AccountStatus.PENDING_EMAIL,
    email_verified: bool = False,
    domain_verified: bool = False,
) -> AccountProfile:
    return AccountProfile(
        account_id=7,
        name="Ada Owner",
        business_name="Acme Claims",
        business_email="ada@acme.test",
        sending_domain="acme.test",
        status=status,
        email_verified=email_verified,
        domain_verified=domain_verified,
        decision_reason="",
    )


class FakeAccountService:
    def __init__(
        self,
        clock: FakeClock,
        profile: AccountProfile | None = None,
    ) -> None:
        self.clock = clock
        self.profile = profile if profile is not None else sample_profile()
        self.key = Ed25519PrivateKey.from_private_bytes(bytes(range(32)))
        self.unreachable = False
        self.license_revoked = False
        self.domain_proof_ready = True
        self.domain_proof_error_code = "domain_proof_missing"
        self.evaluation_status = AccountStatus.APPROVED
        self.license_lifetime = timedelta(hours=48)
        self.license_domain: str | None = None
        self.calls: list[str] = []
        self.documents: list[tuple[str, str]] = []
        self.token_counter = 0
        self.identity_check_available = False
        self.documents_required = True
        self.identity_start_error: AccountServiceError | None = None
        self.identity_start_url = "https://verify.didit.me/session/test-session"

    def rotate_key(self) -> None:
        self.key = Ed25519PrivateKey.from_private_bytes(bytes(range(32, 64)))

    def public_key_bytes(self) -> bytes:
        return self.key.public_key().public_bytes(
            serialization.Encoding.Raw, serialization.PublicFormat.Raw
        )

    def unreachable_error(self) -> Err[AccountServiceError]:
        return Err(
            AccountServiceError(
                AccountServiceErrorKind.UNREACHABLE,
                "unreachable",
                "Account service unreachable.",
            )
        )

    def unauthorized_error(self) -> Err[AccountServiceError]:
        return Err(
            AccountServiceError(
                AccountServiceErrorKind.UNAUTHORIZED,
                "unauthorized",
                "Account token refused.",
            )
        )

    def grant(self) -> AccountGrant:
        return AccountGrant(self.profile, ACCOUNT_TOKEN, PROOF)

    def signup(
        self, details: SignupDetails
    ) -> Result[AccountGrant, AccountServiceError]:
        self.calls.append("signup")
        if self.unreachable:
            return self.unreachable_error()
        self.profile = replace(
            self.profile,
            name=details.name,
            business_name=details.business_name,
            business_email=details.business_email,
            sending_domain=details.sending_domain,
            status=AccountStatus.PENDING_EMAIL,
            email_verified=False,
            domain_verified=False,
        )
        return Ok(self.grant())

    def request_login_code(self, email: str) -> Result[None, AccountServiceError]:
        self.calls.append(f"request_login_code:{email}")
        if self.unreachable:
            return self.unreachable_error()
        return Ok(None)

    def verify_email_code(
        self, account_id: int, code: str
    ) -> Result[AccountGrant, AccountServiceError]:
        self.calls.append(f"verify_email_code:{account_id}")
        if self.unreachable:
            return self.unreachable_error()
        if code != "123456":
            return Err(
                AccountServiceError(
                    AccountServiceErrorKind.INVALID_CODE,
                    "invalid_code",
                    "Incorrect code.",
                )
            )
        self.profile = replace(self.profile, email_verified=True)
        return Ok(self.grant())

    def verify_login_code(
        self, email: str, code: str
    ) -> Result[AccountGrant, AccountServiceError]:
        self.calls.append(f"verify_login_code:{email}")
        if self.unreachable:
            return self.unreachable_error()
        if code != "123456":
            return Err(
                AccountServiceError(
                    AccountServiceErrorKind.INVALID_CODE,
                    "invalid_code",
                    "Incorrect code.",
                )
            )
        self.profile = replace(self.profile, email_verified=True)
        return Ok(self.grant())

    def fetch_account(
        self, account_id: int, account_token: str
    ) -> Result[AccountProfile, AccountServiceError]:
        self.calls.append("fetch_account")
        if account_token != ACCOUNT_TOKEN:
            return self.unauthorized_error()
        if self.unreachable:
            return self.unreachable_error()
        return Ok(self.profile)

    def verify_domain(
        self, account_id: int, account_token: str
    ) -> Result[AccountGrant, AccountServiceError]:
        self.calls.append("verify_domain")
        if self.unreachable:
            return self.unreachable_error()
        if not self.domain_proof_ready:
            return Err(
                AccountServiceError(
                    AccountServiceErrorKind.VALIDATION,
                    self.domain_proof_error_code,
                    "TXT record not found yet.",
                )
            )
        self.profile = replace(
            self.profile, domain_verified=True, status=self.evaluation_status
        )
        return Ok(self.grant())

    def evaluate(
        self, account_id: int, account_token: str
    ) -> Result[AccountGrant, AccountServiceError]:
        self.calls.append("evaluate")
        if self.unreachable:
            return self.unreachable_error()
        self.profile = replace(self.profile, status=self.evaluation_status)
        return Ok(self.grant())

    def start_identity_check(
        self, account_id: int, account_token: str
    ) -> Result[IdentityCheckLaunch, AccountServiceError]:
        self.calls.append("start_identity_check")
        if self.unreachable:
            return self.unreachable_error()
        if self.identity_start_error is not None:
            return Err(self.identity_start_error)
        self.identity_check_available = False
        return Ok(IdentityCheckLaunch(self.identity_start_url))

    def verification_progress(
        self, account_id: int, account_token: str
    ) -> Result[VerificationProgress, AccountServiceError]:
        self.calls.append("verification_progress")
        if self.unreachable:
            return self.unreachable_error()
        outcomes = {
            AccountStatus.APPROVED: VerificationOutcome.VERIFIED,
            AccountStatus.PENDING_EMAIL: VerificationOutcome.EMAIL_REQUIRED,
            AccountStatus.REJECTED: VerificationOutcome.REJECTED,
            AccountStatus.SUSPENDED: VerificationOutcome.SUSPENDED,
        }
        outcome = outcomes.get(self.profile.status, VerificationOutcome.IN_PROGRESS)
        waiting = outcome is VerificationOutcome.IN_PROGRESS
        return Ok(
            VerificationProgress(
                outcome=outcome,
                identity_check_available=waiting and self.identity_check_available,
                documents_required=waiting and self.documents_required,
            )
        )

    def upload_document(
        self, account_id: int, account_token: str, upload: DocumentUpload
    ) -> Result[None, AccountServiceError]:
        self.calls.append(f"upload_document:{upload.kind}")
        if self.unreachable:
            return self.unreachable_error()
        self.documents.append((upload.kind, upload.filename))
        return Ok(None)

    def issue_license(
        self, account_id: int, account_token: str
    ) -> Result[LicenseGrant, AccountServiceError]:
        self.calls.append("issue_license")
        if account_token != ACCOUNT_TOKEN:
            return self.unauthorized_error()
        return self.make_license()

    def refresh_license(
        self, account_id: int, account_token: str, license_token: str
    ) -> Result[LicenseGrant, AccountServiceError]:
        self.calls.append("refresh_license")
        if account_token != ACCOUNT_TOKEN:
            return self.unauthorized_error()
        if self.license_revoked:
            return Err(
                AccountServiceError(
                    AccountServiceErrorKind.FORBIDDEN,
                    "license_revoked",
                    "License revoked.",
                )
            )
        return self.make_license()

    def make_license(self) -> Result[LicenseGrant, AccountServiceError]:
        if self.unreachable:
            return self.unreachable_error()
        if self.profile.status is not AccountStatus.APPROVED:
            return Err(
                AccountServiceError(
                    AccountServiceErrorKind.FORBIDDEN,
                    "not_approved",
                    "Only approved accounts get a license.",
                )
            )
        self.token_counter += 1
        now = self.clock.now()
        expires = now + self.license_lifetime
        header = encode(json.dumps({"alg": "EdDSA", "typ": "JWT"}).encode())
        payload = encode(
            json.dumps(
                {
                    "sub": str(self.profile.account_id),
                    "domain": self.license_domain or self.profile.sending_domain,
                    "iat": int(now.timestamp()),
                    "exp": int(expires.timestamp()),
                    "jti": f"token-{self.token_counter}",
                }
            ).encode()
        )
        signing_input = f"{header}.{payload}"
        signature = encode(self.key.sign(signing_input.encode()))
        return Ok(LicenseGrant(f"{signing_input}.{signature}", expires))

    def public_key(self) -> Result[bytes, AccountServiceError]:
        self.calls.append("public_key")
        if self.unreachable:
            return self.unreachable_error()
        return Ok(self.public_key_bytes())
