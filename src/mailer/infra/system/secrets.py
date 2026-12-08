import secrets

from mailer.domain.errors import ProgrammerError

DIGIT_BASE = 10


class SystemSecretSource:
    def token_bytes(self, length: int) -> bytes:
        if length < 0:
            raise ProgrammerError("Token length must not be negative.")
        return secrets.token_bytes(length)

    def numeric_code(self, digits: int) -> str:
        if digits < 1:
            raise ProgrammerError("Numeric code needs at least one digit.")
        return "".join(str(secrets.randbelow(DIGIT_BASE)) for _ in range(digits))
