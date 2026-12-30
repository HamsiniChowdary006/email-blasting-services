import base64
import json
import urllib.error
import urllib.request
from datetime import datetime
from typing import Callable, Mapping
from urllib.parse import urlsplit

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
    trusted_identity_start_url,
)
from mailer.domain.errors import Err, Ok, Result
from mailer.infra.system.http_client import http_request
from mailer.infra.system.license_token import (
    ED25519_PUBLIC_KEY_BYTES,
    decode_base64,
)

Transport = Callable[[str, str, dict[str, str], bytes], tuple[int, bytes]]
TIMEOUT_SECONDS = 35.0
MAX_ATTEMPTS = 3
MAX_URL_PORT = 65535
HTTP_OK = 200
HTTP_CREATED = 201
MAX_RESPONSE_BYTES = 1024 * 1024

KIND_BY_CODE = {
    "invalid_code": AccountServiceErrorKind.INVALID_CODE,
    "no_challenge": AccountServiceErrorKind.INVALID_CODE,
    "code_expired": AccountServiceErrorKind.EXPIRED_CODE,
    "not_approved": AccountServiceErrorKind.FORBIDDEN,
    "license_revoked": AccountServiceErrorKind.FORBIDDEN,
    "rate_limited": AccountServiceErrorKind.RATE_LIMITED,
    "email_taken": AccountServiceErrorKind.CONFLICT,
    "domain_already_verified": AccountServiceErrorKind.CONFLICT,
    "account_not_found": AccountServiceErrorKind.NOT_FOUND,
    "bad_account_token": AccountServiceErrorKind.UNAUTHORIZED,
    "otp_delivery_failed": AccountServiceErrorKind.DELIVERY_FAILED,
    "email_not_verified": AccountServiceErrorKind.FORBIDDEN,
    "identity_check_disabled": AccountServiceErrorKind.FORBIDDEN,
    "identity_provider_unavailable": AccountServiceErrorKind.UNREACHABLE,
}


class NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(
        self, req: urllib.request.Request, *args: object
    ) -> urllib.request.Request | None:
        return None


def urllib_transport(
    method: str, url: str, headers: dict[str, str], body: bytes
) -> tuple[int, bytes]:
    request = http_request(
        url, data=body if body else None, headers=headers, method=method
    )
    opener = urllib.request.build_opener(NoRedirectHandler())
    try:
        with opener.open(request, timeout=TIMEOUT_SECONDS) as response:
            return int(response.status), response.read(MAX_RESPONSE_BYTES + 1)
    except urllib.error.HTTPError as error:
        return int(error.code), error.read(MAX_RESPONSE_BYTES + 1)


class HttpAccountService:
    def __init__(
        self,
        base_url: str,
        transport: Transport | None = None,
    ) -> None:
        if not trusted_service_url(base_url):
            raise ValueError("Account service URL must be https, or http on localhost.")
        self._base_url = base_url.rstrip("/")
        self._transport = transport if transport is not None else urllib_transport

    def signup(
        self, details: SignupDetails
    ) -> Result[AccountGrant, AccountServiceError]:
        body = {
            "name": details.name,
            "business_name": details.business_name,
            "business_email": details.business_email,
            "sending_domain": details.sending_domain,
            "intended_use": details.intended_use,
        }
        return self.grant_result(self.call("POST", "/accounts", body))

    def request_login_code(self, email: str) -> Result[None, AccountServiceError]:
        result = self.call("POST", "/accounts/login/request", {"email": email})
        return none_result(result)

    def verify_email_code(
        self, account_id: int, code: str
    ) -> Result[AccountGrant, AccountServiceError]:
        path = f"/accounts/{account_id}/verify-email"
        return self.grant_result(self.call("POST", path, {"code": code}))

    def verify_login_code(
        self, email: str, code: str
    ) -> Result[AccountGrant, AccountServiceError]:
        body = {"email": email, "code": code}
        return self.grant_result(self.call("POST", "/accounts/login/verify", body))

    def fetch_account(
        self, account_id: int, account_token: str
    ) -> Result[AccountProfile, AccountServiceError]:
        result = self.call("GET", f"/accounts/{account_id}", None, account_token)
        if isinstance(result, Err):
            return result
        profile = profile_from(result.value)
        if profile is None:
            return Err(bad_response())
        return Ok(profile)

    def verify_domain(
        self, account_id: int, account_token: str
    ) -> Result[AccountGrant, AccountServiceError]:
        path = f"/accounts/{account_id}/verify-domain"
        result = self.call("POST", path, {}, account_token)
        return self.grant_result(result, account_token)

    def evaluate(
        self, account_id: int, account_token: str
    ) -> Result[AccountGrant, AccountServiceError]:
        path = f"/accounts/{account_id}/evaluate"
        result = self.call("POST", path, {}, account_token)
        return self.grant_result(result, account_token)

    def start_identity_check(
        self, account_id: int, account_token: str
    ) -> Result[IdentityCheckLaunch, AccountServiceError]:
        path = f"/accounts/{account_id}/identity-check"
        result = self.call("POST", path, {}, account_token)
        if isinstance(result, Err):
            return result
        start_url = text_value(result.value, "start_url")
        if not trusted_identity_start_url(start_url):
            return Err(bad_response())
        return Ok(IdentityCheckLaunch(start_url))

    def verification_progress(
        self, account_id: int, account_token: str
    ) -> Result[VerificationProgress, AccountServiceError]:
        path = f"/accounts/{account_id}/verification"
        result = self.call("GET", path, None, account_token)
        if isinstance(result, Err):
            return result
        progress = progress_from(result.value)
        if progress is None:
            return Err(bad_response())
        return Ok(progress)

    def upload_document(
        self, account_id: int, account_token: str, upload: DocumentUpload
    ) -> Result[None, AccountServiceError]:
        body = {
            "kind": upload.kind,
            "filename": upload.filename,
            "content_type": upload.content_type,
            "content_base64": base64.b64encode(upload.content).decode(),
        }
        path = f"/accounts/{account_id}/documents"
        return none_result(self.call("POST", path, body, account_token))

    def issue_license(
        self, account_id: int, account_token: str
    ) -> Result[LicenseGrant, AccountServiceError]:
        path = f"/accounts/{account_id}/license"
        return license_result(self.call("POST", path, {}, account_token))

    def refresh_license(
        self, account_id: int, account_token: str, license_token: str
    ) -> Result[LicenseGrant, AccountServiceError]:
        path = f"/accounts/{account_id}/license/refresh"
        body = {"license_token": license_token}
        return license_result(self.call("POST", path, body, account_token))

    def public_key(self) -> Result[bytes, AccountServiceError]:
        result = self.call("GET", "/license/public-key", None)
        if isinstance(result, Err):
            return result
        if result.value.get("algorithm") != "EdDSA":
            return Err(bad_response())
        key = decode_base64(text_value(result.value, "public_key"))
        if key is None or len(key) != ED25519_PUBLIC_KEY_BYTES:
            return Err(bad_response())
        return Ok(key)

    def grant_result(
        self,
        result: Result[dict[str, object], AccountServiceError],
        fallback_token: str = "",
    ) -> Result[AccountGrant, AccountServiceError]:
        if isinstance(result, Err):
            return result
        grant = grant_from(result.value, fallback_token)
        if grant is None:
            return Err(bad_response())
        return Ok(grant)

    def call(
        self,
        method: str,
        path: str,
        body: Mapping[str, object] | None,
        account_token: str = "",
    ) -> Result[dict[str, object], AccountServiceError]:
        headers = {"Accept": "application/json"}
        payload = b""
        if body is not None:
            payload = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        if account_token:
            headers["Authorization"] = f"Bearer {account_token}"
        for attempt in range(MAX_ATTEMPTS):
            try:
                status, raw = self._transport(
                    method, self._base_url + path, headers, payload
                )
            except OSError:
                if attempt == MAX_ATTEMPTS - 1:
                    return Err(
                        AccountServiceError(
                            AccountServiceErrorKind.UNREACHABLE,
                            "unreachable",
                            "The account service could not be reached. "
                            "It may still be waking up; wait a moment and try again.",
                        )
                    )
                continue
            else:
                return parse_response(status, raw)
        return Err(bad_response())


def parse_response(
    status: int, raw: bytes
) -> Result[dict[str, object], AccountServiceError]:
    if len(raw) > MAX_RESPONSE_BYTES:
        return Err(bad_response())
    try:
        parsed: object = json.loads(raw) if raw else {}
    except (ValueError, RecursionError):
        return Err(bad_response())
    if not isinstance(parsed, dict):
        return Err(bad_response())
    if status in (HTTP_OK, HTTP_CREATED):
        return Ok(parsed)
    return Err(error_from(status, parsed))


def error_from(status: int, parsed: dict[str, object]) -> AccountServiceError:
    code = text_value(parsed, "error") or f"http_{status}"
    message = text_value(parsed, "message") or "The account service refused."
    kind = KIND_BY_CODE.get(code, kind_for_status(status))
    return AccountServiceError(kind, code, message)


def kind_for_status(status: int) -> AccountServiceErrorKind:
    mapping = {
        401: AccountServiceErrorKind.UNAUTHORIZED,
        403: AccountServiceErrorKind.FORBIDDEN,
        404: AccountServiceErrorKind.NOT_FOUND,
        409: AccountServiceErrorKind.CONFLICT,
        422: AccountServiceErrorKind.VALIDATION,
        429: AccountServiceErrorKind.RATE_LIMITED,
    }
    return mapping.get(status, AccountServiceErrorKind.BAD_RESPONSE)


def bad_response() -> AccountServiceError:
    return AccountServiceError(
        AccountServiceErrorKind.BAD_RESPONSE,
        "bad_response",
        "The account service sent an unexpected reply.",
    )


def none_result(
    result: Result[dict[str, object], AccountServiceError],
) -> Result[None, AccountServiceError]:
    if isinstance(result, Err):
        return result
    return Ok(None)


def license_result(
    result: Result[dict[str, object], AccountServiceError],
) -> Result[LicenseGrant, AccountServiceError]:
    if isinstance(result, Err):
        return result
    token = text_value(result.value, "license_token")
    if not token:
        return Err(bad_response())
    return Ok(LicenseGrant(token, parse_datetime(result.value.get("expires_at"))))


def parse_datetime(value: object) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def grant_from(parsed: dict[str, object], fallback_token: str) -> AccountGrant | None:
    profile = profile_from(parsed)
    token = text_value(parsed, "account_token") or fallback_token
    if profile is None or not token:
        return None
    return AccountGrant(profile, token, proof_from(parsed.get("domain_proof")))


def profile_from(parsed: dict[str, object]) -> AccountProfile | None:
    try:
        status = AccountStatus(text_value(parsed, "status"))
    except ValueError:
        return None
    account_id = parsed.get("account_id")
    if isinstance(account_id, bool) or not isinstance(account_id, int):
        return None
    if account_id <= 0 or not text_value(parsed, "sending_domain"):
        return None
    return AccountProfile(
        account_id=account_id,
        name=text_value(parsed, "name"),
        business_name=text_value(parsed, "business_name"),
        business_email=text_value(parsed, "business_email"),
        sending_domain=text_value(parsed, "sending_domain"),
        status=status,
        email_verified=parsed.get("email_verified") is True,
        domain_verified=parsed.get("domain_verified") is True,
        decision_reason=text_value(parsed, "decision_reason"),
    )


def progress_from(parsed: dict[str, object]) -> VerificationProgress | None:
    try:
        outcome = VerificationOutcome(text_value(parsed, "status"))
    except ValueError:
        return None
    return VerificationProgress(
        outcome=outcome,
        identity_check_available=parsed.get("identity_check_available") is True,
        documents_required=parsed.get("documents_required") is True,
    )


def proof_from(value: object) -> DomainProof | None:
    if not isinstance(value, dict):
        return None
    txt_name = text_value(value, "txt_name")
    txt_value = text_value(value, "txt_value")
    if not txt_name or not txt_value:
        return None
    return DomainProof(txt_name, txt_value)


def text_value(parsed: dict[str, object], name: str) -> str:
    value = parsed.get(name)
    return value if isinstance(value, str) else ""


def trusted_service_url(value: str) -> bool:
    try:
        parsed = urlsplit(value)
        port = parsed.port
    except ValueError:
        return False
    if not clean_service_url(parsed.hostname, parsed.username, parsed.password):
        return False
    if parsed.query or parsed.fragment:
        return False
    if port is not None and not 0 < port <= MAX_URL_PORT:
        return False
    if parsed.scheme == "https":
        return True
    return parsed.scheme == "http" and parsed.hostname in ("localhost", "127.0.0.1")


def clean_service_url(
    hostname: str | None, username: str | None, password: str | None
) -> bool:
    return bool(hostname) and not username and not password
