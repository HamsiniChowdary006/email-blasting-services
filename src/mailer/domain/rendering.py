import html
import re
from dataclasses import dataclass, field
from enum import Enum

from mailer.domain.errors import Err, Ok, ProgrammerError, Result
from mailer.domain.records import NewRecipient
from mailer.domain.values import EmailAddress

PLACEHOLDER_NAMES = ("first_name", "last_name", "company")
PLACEHOLDER_PATTERN = re.compile(r"\{\{([^{}]*)\}\}")
LIST_UNSUBSCRIBE_HEADER = "List-Unsubscribe"
LIST_UNSUBSCRIBE_POST_HEADER = "List-Unsubscribe-Post"
ONE_CLICK_VALUE = "List-Unsubscribe=One-Click"
_RENDER_SEAL = object()


class RenderErrorKind(Enum):
    UNKNOWN_PLACEHOLDER = "unknown_placeholder"
    MALFORMED_PLACEHOLDER = "malformed_placeholder"
    EMPTY_SUBJECT = "empty_subject"
    EMPTY_BODY = "empty_body"
    SUBJECT_HEADER_INJECTION = "subject_header_injection"
    MISSING_POSTAL_ADDRESS = "missing_postal_address"
    MISSING_COMPANY_NAME = "missing_company_name"
    INVALID_UNSUBSCRIBE_URL = "invalid_unsubscribe_url"


@dataclass(frozen=True)
class RenderFailure:
    kind: RenderErrorKind
    placeholder: str = ""


@dataclass(frozen=True)
class SenderIdentity:
    from_address: EmailAddress
    reply_to: EmailAddress
    company_name: str
    postal_address: str
    from_name: str = ""


@dataclass(frozen=True)
class RenderRequest:
    subject_template: str
    body_template: str
    recipient: NewRecipient
    sender: SenderIdentity
    unsubscribe_url: str


@dataclass(frozen=True)
class RenderedMessage:
    to: EmailAddress
    from_address: EmailAddress
    from_name: str
    reply_to: EmailAddress
    subject: str
    text_body: str
    html_body: str
    headers: tuple[tuple[str, str], ...]
    _seal: object = field(default=None, repr=False, compare=False)

    def __post_init__(self) -> None:
        if self._seal is not _RENDER_SEAL:
            raise ProgrammerError("RenderedMessage is built only by render_message.")
        url = unsubscribe_url_from_headers(self.headers)
        if url is None or url not in self.text_body or url not in self.html_body:
            raise ProgrammerError("RenderedMessage requires the unsubscribe link.")
        if not self.subject.strip() or "\r" in self.subject or "\n" in self.subject:
            raise ProgrammerError("RenderedMessage requires a safe subject.")


def unsubscribe_url_from_headers(
    headers: tuple[tuple[str, str], ...],
) -> str | None:
    values = dict(headers)
    raw = values.get(LIST_UNSUBSCRIBE_HEADER, "")
    if values.get(LIST_UNSUBSCRIBE_POST_HEADER) != ONE_CLICK_VALUE:
        return None
    if not (raw.startswith("<https://") and raw.endswith(">")):
        return None
    return raw[1:-1]


def validate_template(
    subject_template: str, body_template: str
) -> Result[None, RenderFailure]:
    for template in (subject_template, body_template):
        failure = placeholder_failure(template)
        if failure is not None:
            return Err(failure)
    if not subject_template.strip():
        return Err(RenderFailure(RenderErrorKind.EMPTY_SUBJECT))
    if not body_template.strip():
        return Err(RenderFailure(RenderErrorKind.EMPTY_BODY))
    return Ok(None)


def placeholder_failure(template: str) -> RenderFailure | None:
    remainder = PLACEHOLDER_PATTERN.sub("", template)
    if "{{" in remainder or "}}" in remainder:
        return RenderFailure(RenderErrorKind.MALFORMED_PLACEHOLDER)
    for match in PLACEHOLDER_PATTERN.finditer(template):
        name = match.group(1).strip()
        if name not in PLACEHOLDER_NAMES:
            return RenderFailure(RenderErrorKind.UNKNOWN_PLACEHOLDER, name)
    return None


def substitute(template: str, recipient: NewRecipient) -> str:
    values = {
        "first_name": recipient.first_name,
        "last_name": recipient.last_name,
        "company": recipient.company,
    }
    return PLACEHOLDER_PATTERN.sub(
        lambda match: values[match.group(1).strip()], template
    )


def request_failure(request: RenderRequest) -> RenderFailure | None:
    template_result = validate_template(request.subject_template, request.body_template)
    if isinstance(template_result, Err):
        return template_result.error
    subject = substitute(request.subject_template, request.recipient)
    checks = (
        (
            RenderErrorKind.MISSING_POSTAL_ADDRESS,
            not request.sender.postal_address.strip(),
        ),
        (
            RenderErrorKind.MISSING_COMPANY_NAME,
            not request.sender.company_name.strip(),
        ),
        (
            RenderErrorKind.INVALID_UNSUBSCRIBE_URL,
            not valid_unsubscribe_url(request.unsubscribe_url),
        ),
        (
            RenderErrorKind.SUBJECT_HEADER_INJECTION,
            "\r" in subject or "\n" in subject,
        ),
        (RenderErrorKind.EMPTY_SUBJECT, not subject.strip()),
    )
    return next((RenderFailure(kind) for kind, failed in checks if failed), None)


def valid_unsubscribe_url(url: str) -> bool:
    return url.startswith("https://") and " " not in url and "\n" not in url


def render_message(request: RenderRequest) -> Result[RenderedMessage, RenderFailure]:
    failure = request_failure(request)
    if failure is not None:
        return Err(failure)
    subject = substitute(request.subject_template, request.recipient).strip()
    body = substitute(request.body_template, request.recipient).strip()
    message = RenderedMessage(
        request.recipient.email,
        request.sender.from_address,
        request.sender.from_name,
        request.sender.reply_to,
        subject,
        text_body_with_footer(body, request),
        html_body_with_footer(body, request),
        (
            (LIST_UNSUBSCRIBE_HEADER, f"<{request.unsubscribe_url}>"),
            (LIST_UNSUBSCRIBE_POST_HEADER, ONE_CLICK_VALUE),
        ),
        _RENDER_SEAL,
    )
    return Ok(message)


def text_body_with_footer(body: str, request: RenderRequest) -> str:
    footer = "\n".join(
        (
            "--",
            request.sender.company_name.strip(),
            request.sender.postal_address.strip(),
            f"Unsubscribe: {request.unsubscribe_url}",
        )
    )
    return f"{body}\n\n{footer}\n"


def html_body_with_footer(body: str, request: RenderRequest) -> str:
    paragraphs = "".join(
        f"<p>{html.escape(paragraph).replace(chr(10), '<br>')}</p>"
        for paragraph in body.split("\n\n")
        if paragraph.strip()
    )
    company = html.escape(request.sender.company_name.strip())
    postal = html.escape(request.sender.postal_address.strip()).replace("\n", "<br>")
    url = html.escape(request.unsubscribe_url, quote=True)
    footer = f'<hr><p>{company}<br>{postal}<br><a href="{url}">Unsubscribe</a></p>'
    return f"<html><body>{paragraphs}{footer}</body></html>"
