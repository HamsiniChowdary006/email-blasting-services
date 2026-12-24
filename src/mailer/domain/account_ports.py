from datetime import datetime
from typing import Protocol

from mailer.domain.account import (
    AccountGrant,
    AccountProfile,
    AccountServiceError,
    DocumentUpload,
    IdentityCheckLaunch,
    LicenseClaims,
    LicenseGrant,
    SignupDetails,
    VerificationProgress,
)
from mailer.domain.errors import Result
from mailer.domain.records import LicenseStatus


class LicenseProvider(Protocol):
    def status(self) -> LicenseStatus: ...

    def allows_sending_from(self, domain: str) -> bool: ...


class LicenseTokenVerifier(Protocol):
    def verify(
        self, public_key: bytes, token: str, now: datetime
    ) -> Result[LicenseClaims, str]: ...


class AccountService(Protocol):
    def signup(
        self, details: SignupDetails
    ) -> Result[AccountGrant, AccountServiceError]: ...

    def request_login_code(self, email: str) -> Result[None, AccountServiceError]: ...

    def verify_email_code(
        self, account_id: int, code: str
    ) -> Result[AccountGrant, AccountServiceError]: ...

    def verify_login_code(
        self, email: str, code: str
    ) -> Result[AccountGrant, AccountServiceError]: ...

    def fetch_account(
        self, account_id: int, account_token: str
    ) -> Result[AccountProfile, AccountServiceError]: ...

    def verify_domain(
        self, account_id: int, account_token: str
    ) -> Result[AccountGrant, AccountServiceError]: ...

    def evaluate(
        self, account_id: int, account_token: str
    ) -> Result[AccountGrant, AccountServiceError]: ...

    def start_identity_check(
        self, account_id: int, account_token: str
    ) -> Result[IdentityCheckLaunch, AccountServiceError]: ...

    def verification_progress(
        self, account_id: int, account_token: str
    ) -> Result[VerificationProgress, AccountServiceError]: ...

    def upload_document(
        self, account_id: int, account_token: str, upload: DocumentUpload
    ) -> Result[None, AccountServiceError]: ...

    def issue_license(
        self, account_id: int, account_token: str
    ) -> Result[LicenseGrant, AccountServiceError]: ...

    def refresh_license(
        self, account_id: int, account_token: str, license_token: str
    ) -> Result[LicenseGrant, AccountServiceError]: ...

    def public_key(self) -> Result[bytes, AccountServiceError]: ...
