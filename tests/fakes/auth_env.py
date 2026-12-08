import re
from dataclasses import dataclass
from pathlib import Path

from mailer.application.auth import AuthConfig, AuthDeps, ensure_client_user
from mailer.domain.errors import Ok
from mailer.domain.transactional import TransactionalMessage
from mailer.infra.db.otp_repository import SqliteOtpChallengeRepository
from mailer.infra.db.session_repository import SqliteSessionRepository
from mailer.infra.db.user_repository import SqliteUserRepository
from mailer.infra.system.rate_limiter import SingleProcessRateLimiter
from tests.fakes.messages import address
from tests.fakes.sending import SendingEnv, make_sending_env

CLIENT_EMAIL = "client@example.com"
FIRST_CODE = "123456"
SECOND_CODE = "654321"
WRONG_CODE = "999999"
IP = "203.0.113.7"
OTHER_IP = "198.51.100.9"


class SequencedSecretSource:
    def __init__(self) -> None:
        self.codes = [FIRST_CODE, SECOND_CODE, "111111", "222222", "333333"]
        self.token_counter = 0

    def token_bytes(self, length: int) -> bytes:
        self.token_counter += 1
        return bytes([self.token_counter % 256]) * length

    def numeric_code(self, digits: int) -> str:
        code = self.codes.pop(0) if self.codes else "9" * digits
        return code[:digits].rjust(digits, "0")


@dataclass
class AuthEnv:
    sending: SendingEnv
    deps: AuthDeps
    secrets: SequencedSecretSource


def auth_config() -> AuthConfig:
    return AuthConfig(
        client_email=address(CLIENT_EMAIL),
        sender_address=address("sender@send.example.com"),
        reply_to_address=address("reply@example.com"),
        company_name="Claims Co",
        app_secret=b"test-app-secret-0123456789abcdef",
    )


def make_auth_env(tmp_path: Path, config: AuthConfig | None = None) -> AuthEnv:
    sending = make_sending_env(tmp_path)
    secrets = SequencedSecretSource()
    deps = AuthDeps(
        users=SqliteUserRepository(sending.database),
        otps=SqliteOtpChallengeRepository(sending.database),
        sessions=SqliteSessionRepository(sending.database),
        app_state=sending.app_state,
        audit=sending.audit,
        transactions=sending.database,
        sending=sending.deps,
        clock=sending.clock,
        secrets=secrets,
        rate_limiter=SingleProcessRateLimiter(sending.clock),
        config=config if config is not None else auth_config(),
    )
    ensure_client_user(deps)
    return AuthEnv(sending, deps, secrets)


def latest_code(env: AuthEnv) -> str:
    message = env.sending.gateway.messages[-1]
    assert isinstance(message, TransactionalMessage)
    match = re.search(r"\b(\d{6})\b", message.text_body)
    assert match is not None
    return match.group(1)


def login(env: AuthEnv) -> str:
    from mailer.application.auth import request_otp, verify_otp

    request_otp(env.deps, CLIENT_EMAIL, IP)
    result = verify_otp(env.deps, CLIENT_EMAIL, latest_code(env), IP)
    assert isinstance(result, Ok)
    return result.value.raw_session_id
