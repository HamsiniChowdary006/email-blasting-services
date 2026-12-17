from dataclasses import dataclass, field
from enum import Enum

from mailer.domain.errors import Err, Ok, ProgrammerError, Result
from mailer.domain.values import EmailAddress, email_address

_TRANSACTIONAL_SEAL = object()
FIRST_PRINTABLE_CHARACTER = 0x20
DELETE_CHARACTER = 0x7F


class TransactionalErrorKind(Enum):
    EMPTY_SUBJECT = "empty_subject"
    SUBJECT_HEADER_INJECTION = "subject_header_injection"
    EMPTY_TEXT_BODY = "empty_text_body"
    EMPTY_HTML_BODY = "empty_html_body"
    INVALID_ADDRESS = "invalid_address"


@dataclass(frozen=True)
class TransactionalFailure:
    kind: TransactionalErrorKind
    field: str = ""


@dataclass(frozen=True)
class TransactionalRequest:
    to: EmailAddress
    from_address: EmailAddress
    reply_to: EmailAddress
    subject: str
    text_body: str
    html_body: str | None = None
    from_name: str = ""


@dataclass(frozen=True)
class TransactionalMessage:
    to: EmailAddress
    from_address: EmailAddress
    from_name: str
    reply_to: EmailAddress
    subject: str
    text_body: str
    html_body: str | None
    _seal: object = field(default=None, repr=False, compare=False)

    def __post_init__(self) -> None:
        if self._seal is not _TRANSACTIONAL_SEAL:
            raise ProgrammerError(
                "TransactionalMessage is built only by build_transactional_message."
            )
        if not safe_subject(self.subject) or not self.subject.strip():
            raise ProgrammerError("TransactionalMessage requires a safe subject.")
        if not self.text_body.strip():
            raise ProgrammerError("TransactionalMessage requires a text body.")
        if self.html_body is not None and not self.html_body.strip():
            raise ProgrammerError("TransactionalMessage HTML body must not be empty.")


def build_transactional_message(
    request: TransactionalRequest,
) -> Result[TransactionalMessage, TransactionalFailure]:
    failure = request_failure(request)
    if failure is not None:
        return Err(failure)
    message = TransactionalMessage(
        normalized_address(request.to),
        normalized_address(request.from_address),
        request.from_name.strip(),
        normalized_address(request.reply_to),
        request.subject.strip(),
        request.text_body,
        request.html_body,
        _TRANSACTIONAL_SEAL,
    )
    return Ok(message)


def request_failure(request: TransactionalRequest) -> TransactionalFailure | None:
    checks = (
        (TransactionalErrorKind.EMPTY_SUBJECT, not request.subject.strip()),
        (
            TransactionalErrorKind.SUBJECT_HEADER_INJECTION,
            not safe_subject(request.subject),
        ),
        (
            TransactionalErrorKind.SUBJECT_HEADER_INJECTION,
            not safe_subject(request.from_name),
        ),
        (TransactionalErrorKind.EMPTY_TEXT_BODY, not request.text_body.strip()),
        (
            TransactionalErrorKind.EMPTY_HTML_BODY,
            request.html_body is not None and not request.html_body.strip(),
        ),
    )
    failure = next(
        (TransactionalFailure(kind) for kind, failed in checks if failed), None
    )
    if failure is not None:
        return failure
    return invalid_address_failure(request)


def invalid_address_failure(
    request: TransactionalRequest,
) -> TransactionalFailure | None:
    addresses = (
        ("to", request.to),
        ("from_address", request.from_address),
        ("reply_to", request.reply_to),
    )
    return next(
        (
            TransactionalFailure(TransactionalErrorKind.INVALID_ADDRESS, field_name)
            for field_name, address_value in addresses
            if isinstance(email_address(address_value.value), Err)
        ),
        None,
    )


def normalized_address(address_value: EmailAddress) -> EmailAddress:
    result = email_address(address_value.value)
    if isinstance(result, Err):
        raise ProgrammerError("TransactionalMessage requires valid addresses.")
    return result.value


def safe_subject(subject: str) -> bool:
    return all(
        ord(character) >= FIRST_PRINTABLE_CHARACTER
        and ord(character) != DELETE_CHARACTER
        for character in subject
    )
